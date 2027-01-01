"""What one line of the router's log says, apart from who it was."""

import json

import pytest

from app.modules.analytics.countries import country_of
from app.modules.analytics.reading import device_of, read_line
from app.modules.analytics.robots import robot_name

FIREFOX = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:140.0) Gecko/20100101 Firefox/140.0"


def line(headers=None, *, remote_ip="172.18.0.1", status=200, size=1000, **more):
    return read_line(json.dumps({
        "ts": 1_800_000_000.5, "logger": "http.log.access.log0", "status": status, "size": size,
        "request": {"remote_ip": remote_ip, "method": "GET", "host": "shop.example", "uri": "/",
                    "headers": {"User-Agent": [FIREFOX]} | (headers or {})},
        "resp_headers": {"Content-Type": ["text/html"]}, **more,
    }))


@pytest.mark.parametrize("address, country", [
    ("8.8.8.8", "US"), ("2a01:e0a::1", "FR"), ("::ffff:8.8.8.8", "US"),
    ("10.0.0.1", ""), ("127.0.0.1", ""), ("::1", ""), ("fe80::1%eth0", ""), ("255.255.255.255", ""),
    ("nonsense", ""), ("", ""),
])
def test_the_country_of_an_address(address, country):
    assert country_of(address) == country


@pytest.mark.parametrize("agent, name", [
    ("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", "Googlebot"),
    ("Mozilla/5.0 AppleWebKit/537.36 (compatible; GPTBot/1.2; +https://openai.com/gptbot)", "GPTBot"),
    ("ClaudeBot/1.0", "ClaudeBot"), ("curl/8.5.0", "curl"), ("somebodys-crawler/1", "Other"),
    ("", "Without a name"), (FIREFOX, ""),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
     "Version/18.5 Mobile/15E148 Safari/604.1", ""),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 "
     "Safari/537.36 Edg/143.0.0.0", ""),
])
def test_a_robot_has_a_name_and_a_person_none(agent, name):
    assert robot_name(agent) == name


@pytest.mark.parametrize("agent, device", [
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) Mobile/15E148 Safari/604.1", "phone"),
    ("Mozilla/5.0 (Linux; Android 15; Pixel 9) Chrome/143.0 Mobile Safari/537.36", "phone"),
    ("Mozilla/5.0 (iPad; CPU OS 18_5 like Mac OS X) Mobile/15E148 Safari/604.1", "tablet"),
    ("Mozilla/5.0 (Linux; Android 15; SM-X910) Chrome/143.0 Safari/537.36", "tablet"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/143.0 Safari/537.36", "computer"),
    ("Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Firefox/140.0", "computer"), (FIREFOX, "computer"),
    ("Something else", ""), ("", ""),
])
def test_what_it_was_opened_on(agent, device):
    assert device_of(agent) == device


def test_cloudflares_country_only_beside_its_address():
    assert line({"Cf-Ipcountry": ["RS"], "Cf-Connecting-Ip": ["8.8.8.8"]}).country == "RS"
    assert line({"Cf-Ipcountry": ["RS"]}, remote_ip="8.8.8.8").country == "US"
    for unusable in ("<b>", "XX", "T1", "", "\u00c9\u00c9"):
        assert line({"Cf-Ipcountry": [unusable], "Cf-Connecting-Ip": ["8.8.8.8"]}).country == "US"


def test_how_long_it_took():
    assert line(duration=0.1404).milliseconds == 140
    assert line(duration=0).milliseconds == 0
    # A line without it, or with nonsense.
    for none in ({}, {"duration": "soon"}, {"duration": -1}, {"duration": None}):
        assert line(**none).milliseconds is None
    # A connection that stays open, and a download: how long they take isn't how slow the site is.
    assert line(duration=3600, status=101).milliseconds is None
    assert line(duration=900, size=60_000_000).milliseconds is None


def test_a_stream_of_events_isnt_a_slow_answer():
    said = line(duration=900, resp_headers={"Content-Type": ["text/event-stream"]})
    assert said is not None and said.milliseconds is None


def test_a_robot_only_the_list_knows_is_one():
    said = line({"User-Agent": ["Mozilla/5.0 (compatible; Bytespider; x@bytedance.com)"]})
    assert said.robot and said.robot_name == "Bytespider" and not said.page
    said = line({"User-Agent": ["facebookexternalhit/1.1"]})
    assert said.robot and said.robot_name == "facebookexternalhit"
    assert line().robot_name == ""


def test_new_and_long_names_dont_hold_up_the_panel():
    from time import perf_counter

    began = perf_counter()
    for n in range(2000):
        assert robot_name(f"Mozilla/5.0 (X11; Linux x86_64) Chrome/{n} " + "x y" * 2500) == ""
    # With every pattern tried on all of it this took minutes.
    assert perf_counter() - began < 10


def test_the_quick_look_misses_no_robot():
    from app.modules.analytics.robots import _known

    patterns = _known()
    assert sum(not always_in for always_in, _, _ in patterns) < 10
    for agent in {name for _, _, name in patterns}:
        slowly = next((name for _, pattern, name in patterns if pattern.search(agent)), None)
        assert slowly is None or robot_name(agent) == slowly
