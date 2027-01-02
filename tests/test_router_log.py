"""Reading the router's log: nobody who visits a site can change how far it was read."""

import asyncio

import pytest

from app.services.router_log import new_lines

AT = "2026-12-23T12:00:00.000000001Z"


class Log:
    def __init__(self, text: str) -> None:
        self.text, self.asked = text, []

    async def container_log(self, _container, *, since=""):
        self.asked.append(since)
        return self.text


def read(text: str, read_to: str = "") -> tuple[list[tuple[str, str]], str]:
    return asyncio.run(new_lines(Log(text), "router", read_to))


@pytest.mark.parametrize("end", ["\x85", "\u2028", "\u2029", "\x0b", "\x0c", "\x1c", "\r"])
def test_a_browsers_name_cant_begin_a_line(end):
    said = f"a{end}2099-01-01T00:00:00.000000000Z b"
    assert read(f"{AT} {said}\n") == ([(AT, said)], AT)


@pytest.mark.parametrize("at", ["zzzZ", "2099-01-01T00:00:00.000000000Z", "2026-12-23T12:00:00Z" + "0" * 60 + "Z", "Z"])
def test_what_isnt_a_time_of_docker_is_passed_over(at):
    assert read(f"{AT} one\n{at} two\n") == ([(AT, "one")], AT)


@pytest.mark.parametrize("kept", ["zzzZ", "2099-01-01T00:00:00.000000000Z"])
def test_a_place_that_cant_be_true_is_left_behind(kept):
    log = Log("")
    _, last = asyncio.run(new_lines(log, "router", kept))
    assert last == log.asked[0] < "2099"
    assert log.asked[0].startswith("20")
