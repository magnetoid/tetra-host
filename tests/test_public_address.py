"""The panel doesn't connect to its own network because a customer typed a name that leads there."""

import asyncio
import socket

import pytest

from app.services.public_address import NoSuchName, NotPublic, public_address, public_addresses


@pytest.fixture
def looked_up(monkeypatch):
    def answers(found):
        def look(host, port, *args, **kwargs):
            if isinstance(found, Exception):
                raise found
            return [
                (socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in found
            ]

        monkeypatch.setattr(socket, "getaddrinfo", look)

    return answers


@pytest.mark.parametrize("answers", [
    ["127.0.0.1"], ["10.0.0.5"], ["172.17.0.1"], ["192.168.1.2"], ["169.254.169.254"], ["100.64.0.1"],
    ["::1"], ["fe80::1"], ["fe80::1%eth0"], ["fd00::1"], ["::ffff:10.0.0.5"], ["64:ff9b::a00:5"],
    ["2002:a00:5::1"], ["0.0.0.0"], ["224.0.0.1"], ["ff0e::1"], ["140.82.121.4", "10.0.0.5"], [],
])
def test_not_public(looked_up, answers):
    looked_up(answers)
    with pytest.raises(NotPublic):
        asyncio.run(public_address("git.example.com"))


@pytest.mark.parametrize(("answers", "chosen"), [
    (["140.82.121.4"], "140.82.121.4"),
    (["2606:50c0:8000::153"], "2606:50c0:8000::153"),
    # A server without IPv6 would never get there.
    (["2606:50c0:8000::153", "140.82.121.4"], "140.82.121.4"),
])
def test_public(looked_up, answers, chosen):
    looked_up(answers)
    assert asyncio.run(public_address("git.example.com")) == chosen


def test_all_of_them_with_the_one_most_servers_reach_first(looked_up):
    looked_up(["2606:50c0:8000::153", "140.82.121.4", "140.82.121.5", "140.82.121.4"])
    assert asyncio.run(public_addresses("git.example.com")) == ["140.82.121.4", "140.82.121.5", "2606:50c0:8000::153"]


@pytest.mark.parametrize("error", [socket.gaierror("no such host"), UnicodeError("label too long")])
def test_an_unknown_name(looked_up, error):
    looked_up(error)
    with pytest.raises(NoSuchName):
        asyncio.run(public_address("nowhere.example"))
