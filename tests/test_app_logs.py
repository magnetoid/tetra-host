"""What an app wrote, taken apart: time, container, how bad it is, and the text."""

import json

import pytest

from app.services.app_logs import LINE_LENGTH, level_of, read

T = "2026-12-23T10:00:0{}.120000000Z"


def test_a_line_has_its_time_and_text():
    (line,) = read(f"web-1  | {T.format(1)} GET /menu 200\n")
    assert line.time.isoformat() == "2026-12-23T10:00:01.120000+00:00"
    assert (line.container, line.level, line.text, line.follows) == ("web-1", "info", "GET /menu 200", False)


def test_containers_are_put_in_the_order_of_time():
    text = "\n".join([
        f"web-1     | {T.format(1)} one", f"web-1     | {T.format(4)} four",
        f"worker-1  | {T.format(2)} two", f"worker-1  | {T.format(3)}   still two",
    ])
    assert [(n.container, n.text) for n in read(text)] == [
        ("web-1", "one"), ("worker-1", "two"), ("worker-1", "  still two"), ("web-1", "four"),
    ]


def test_what_docker_says_itself_stays_where_it_is():
    lines = read(f"web-1  | {T.format(1)} one\nunable to retrieve container logs\nweb-1  | {T.format(2)} \n")
    assert [(n.time is None, n.container, n.text) for n in lines] == [
        (False, "web-1", "one"), (True, "", "unable to retrieve container logs"), (False, "web-1", ""),
    ]
    assert read("") == []


def test_colours_and_odd_line_ends_are_left_out():
    lines = read(f"web-1  | {T.format(1)} \x1b[31mred\x1b[0m\r\nweb-1  | {T.format(2)} a\u2028b\x0bc\x00\n")
    assert [n.text for n in lines] == ["red", "a\u2028b\x0bc"]


def test_a_very_long_line_is_cut():
    (line,) = read(f"web-1  | {T.format(1)} " + "x" * (LINE_LENGTH + 7))
    assert line.text == "x" * LINE_LENGTH + "… (7 more characters)"


def test_a_stack_trace_belongs_to_its_error():
    said = ["ok", "Error: no table", "    at one (a.js:1)", "\tat two", "GET / 200", "  indented"]
    lines = read("\n".join(f"web-1  | {T.format(i)} {text}" for i, text in enumerate(said)))
    assert [n.level for n in lines] == ["info", "error", "error", "error", "info", "info"]
    assert [n.follows for n in lines] == [False, False, True, True, False, False]


@pytest.mark.parametrize("level, text", [
    ("error", "Error: no such table"), ("error", "ValueError: nope"), ("error", "npm ERR! failed"),
    ("error", "Traceback (most recent call last):"), ("error", "2026-12-23 10:00 ERROR db: gone"),
    ("error", 'level=error msg="gone"'), ("error", "[error] 12#12: open() \"/x\""),
    ("error", json.dumps({"level": "fatal", "msg": "x"})), ("error", json.dumps({"level": 50, "msg": "x"})),
    ("warning", json.dumps({"severity": "WARNING"})), ("warning", json.dumps({"level": 40})),
    ("warning", "WARN  slow query"), ("warning", "DeprecationWarning: old"), ("warning", "[warn] low disk"),
    # What the app says of a line counts, not a word in it.
    ("info", "INFO: retrying the failed job"), ("info", json.dumps({"level": "info", "error": None})),
    ("info", 'level=info msg="no error"'), ("info", "LOG:  checkpoint complete"), ("info", json.dumps({"level": 30})),
    ("info", "GET /errors 200"), ("info", "0 errors"), ("info", ""), ("info", "{broken"), ("info", "[1, 2]"),
])
def test_levels(level, text):
    assert level_of(text) == level
