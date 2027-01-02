"""What CrowdSec gets to read: who really asked, and nothing that could be private."""

import json

import pytest

from app.modules.crowdsec.lines import for_engine

CLOUDFLARE = "172.68.10.20"
# Where the web server arrives from: the gateway of the router's network.
GATEWAY = "172.18.0.1"


def line(*, remote_ip="172.18.0.1", uri="/wp-login.php", logger="http.log.access.log0", status=404, answered=None, **headers):
    sent = {name.replace("_", "-"): [value] for name, value in headers.items()}
    return json.dumps({
        "level": "info", "ts": 1798000000.25, "logger": logger, "msg": "handled request",
        "request": {"remote_ip": remote_ip, "client_ip": remote_ip, "proto": "HTTP/1.1", "method": "POST",
                    "host": "shop.apps.example", "uri": uri, "headers": sent},
        "status": status, "size": 10, "resp_headers": answered or {},
    })


def who(**said) -> str | None:
    made = for_engine(line(**said), {GATEWAY})
    return made and json.loads(made)["request"]["client_ip"]


def test_the_web_server_says_who_asked_and_what_the_visitor_wrote_before_that_doesnt_count():
    assert who(X_Forwarded_For="198.51.100.9") == "198.51.100.9"
    assert who(X_Forwarded_For="192.0.2.1, 198.51.100.9") == "198.51.100.9"
    assert who(X_Forwarded_For="2001:db8::7") == "2001:db8::7"


def test_cloudflare_says_whose_request_it_passes_on():
    assert who(X_Forwarded_For=f"198.51.100.9, {CLOUDFLARE}", Cf_Connecting_Ip="198.51.100.9") == "198.51.100.9"


def test_nobody_can_put_the_blame_on_somebody_else():
    # Straight to the server, with a header that only Cloudflare should write.
    assert who(X_Forwarded_For="198.51.100.9", Cf_Connecting_Ip="192.0.2.1") == "198.51.100.9"
    # Straight to the router, with no web server before it.
    assert who(remote_ip="198.51.100.9", X_Forwarded_For="192.0.2.1") == "198.51.100.9"


def test_an_app_on_the_same_server_cant_blame_anybody():
    assert who(remote_ip="172.18.0.7", X_Forwarded_For="198.51.100.9") is None
    assert who(remote_ip="172.18.0.7", X_Forwarded_For=CLOUDFLARE, Cf_Connecting_Ip="198.51.100.9") is None


def test_a_line_has_an_end():
    made = for_engine(line(uri="/" + "\U0001f600" * 9000, X_Forwarded_For="198.51.100.9", User_Agent="\U0001f600" * 9000), {GATEWAY})
    assert len(made.encode()) < 50_000


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.4", "172.18.0.5", "fd00::1", "nonsense", "", "169.254.1.1"])
def test_an_address_that_leads_to_nobody_is_left_out(address):
    assert who(X_Forwarded_For=address) is None


def test_cloudflare_itself_is_never_the_one_to_blame():
    assert who(X_Forwarded_For=CLOUDFLARE) is None
    assert who(X_Forwarded_For=CLOUDFLARE, Cf_Connecting_Ip="nonsense") is None


def test_only_what_is_needed_goes_on():
    made = for_engine(line(
        uri="/reset?token=abc#part", X_Forwarded_For="198.51.100.9", User_Agent="sqlmap/1.8", Cookie="session=abc",
        Referer="https://private.example/abc", Authorization="Bearer abc", Cf_Ray="abc",
        answered={"Www-Authenticate": ["Basic realm=x"], "Set-Cookie": ["session=abc"]},
    ), {GATEWAY})
    assert "abc" not in made
    assert json.loads(made) == {
        "ts": 1798000000.25, "logger": "http.log.access.log0", "status": 404,
        "request": {
            "client_ip": "198.51.100.9", "remote_ip": "198.51.100.9", "method": "POST", "proto": "HTTP/1.1",
            "host": "shop.apps.example", "uri": "/reset", "headers": {"User-Agent": ["sqlmap/1.8"]},
        },
        "resp_headers": {"Www-Authenticate": ["Basic"]},
    }


@pytest.mark.parametrize("text", ["", "not json", "[]", "{}", "null", '{"logger": "http.log.access"}'])
def test_what_isnt_a_request_is_left_out(text):
    assert for_engine(text, {GATEWAY}) is None


def test_other_lines_of_the_router_are_left_out():
    assert for_engine(line(logger="tls", X_Forwarded_For="198.51.100.9"), {GATEWAY}) is None
