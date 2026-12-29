"""How a service is, from Docker's words and its deployments."""

from datetime import UTC, datetime

import pytest

from app.modules.console.state import Failed, History, judge, mixed, words_for
from app.services.docker_engine import StackPart

THEN, NOW = datetime(2026, 12, 20, 9, tzinfo=UTC), datetime(2026, 12, 29, 14, 5, tzinfo=UTC)
LIVE = History(live_since=THEN, live_from=THEN)
FAILED = Failed("d1", "Build failed", NOW, took_over=False)
BROKEN = History(live_since=THEN, live_from=THEN, failed=FAILED)


def parts(**states: str) -> list[StackPart]:
    """``worker="exited 137"`` is a part that ended with that code."""
    found = []
    for name, said in states.items():
        state, _, code = said.partition(" ")
        found.append(StackPart("shop", name.rstrip("_"), state, int(code) if code else None))
    return found


def judged(said, history=LIVE, of=None, **more):
    found = judge(said, of, history, **more)
    return found.state, found.busy, [p.what for p in found.problems]


@pytest.mark.parametrize(("said", "history", "more", "expected"), [
    # It runs, or it doesn't.
    ("running(1)", LIVE, {}, ("running", None, [])),
    ("exited(1)", LIVE, {}, ("stopped", None, [])),
    ("created(1)", LIVE, {}, ("stopped", None, [])),
    ("", LIVE, {}, ("stopped", None, [])),
    ("", History(), {}, ("stopped", None, [])),
    (None, LIVE, {}, ("unknown", None, [])),
    # Somebody is at it.
    ("exited(3)", BROKEN, {"busy": "restoring"}, ("stopped", "restoring", [])),
    ("restarting(1)", BROKEN, {"busy": "deploying"}, ("stopped", "deploying", [])),
    (None, History(), {"busy": "starting"}, ("unknown", "starting", [])),
    # Nothing of it runs.
    ("restarting(1)", LIVE, {}, ("stopped", None, ["Keeps crashing"])),
    ("exited(1), restarting(1)", LIVE, {}, ("stopped", None, ["Keeps crashing"])),
    ("paused(2)", LIVE, {}, ("stopped", None, ["Stands still since its backup"])),
    ("paused(2)", LIVE, {"pausing": True}, ("running", None, [])),
    ("exited(1), paused(2)", LIVE, {"pausing": True}, ("running", None, [])),
    # A failure isn't lost, whatever Docker says.
    ("running(1)", BROKEN, {}, ("running", None, ["Build failed"])),
    ("exited(1)", BROKEN, {}, ("stopped", None, ["Build failed"])),
    ("restarting(1)", BROKEN, {}, ("stopped", None, ["Keeps crashing", "Build failed"])),
    (None, BROKEN, {}, ("unknown", None, ["Build failed"])),
])
def test_how_a_service_is(said, history, more, expected):
    assert judged(said, history, **more) == expected


@pytest.mark.parametrize(("of", "expected"), [
    # A helper that did its work.
    (parts(app="running", migrate="exited 0"), []),
    (parts(app="running", mailer="exited 137"), ["mailer stopped with an error"]),
    (parts(app="running", mailer="dead"), ["mailer stopped with an error"]),
    (parts(app="running", mailer="restarting 1"), ["mailer keeps crashing"]),
    (parts(app="running", mailer="paused"), ["mailer stands still since its backup"]),
    # Somebody on the server asked it to stop, or it waits for one that failed.
    (parts(app="running", mailer="exited 143", web="created"), []),
    # One of its containers is enough.
    ([*parts(app="running", mailer="exited 1"), *parts(mailer="running")], []),
    (parts(app="running", b="exited 1", a="restarting 1"), ["a keeps crashing", "b stopped with an error"]),
    # The second question wasn't answered: nothing is claimed.
    (None, []),
])
def test_an_app_of_several_parts(of, expected):
    assert judged("exited(1), running(9)", of=of) == ("running", None, expected)


def test_a_part_that_a_backup_pauses_is_no_problem():
    said = "paused(1), running(1)"
    of = parts(app="paused", db="running")
    assert judged(said, of=of, pausing=True) == ("running", None, [])
    assert judged(said, of=of) == ("running", None, ["app stands still since its backup"])


def test_only_all_of_it_crashing_is_a_crash():
    assert judge("restarting(1)", None, LIVE).crashing
    assert not judge("restarting(1), running(9)", parts(a="restarting 1", b="running"), LIVE).crashing


def test_what_a_failure_tells():
    [problem] = judge("running(1)", None, BROKEN).problems
    assert (problem.at, problem.deployment, problem.still) == (NOW, "d1", THEN)
    # What doesn't run isn't said to run still.
    for said in ("exited(1)", None):
        assert judge(said, None, BROKEN).problems[0].still is None
    # The version that failed after it took over is the one that runs.
    stays = History(live_since=NOW, live_from=NOW, failed=Failed("d2", "Didn't answer after it went live", NOW, took_over=True))
    assert judge("running(1)", None, stays).problems[0].still is None
    assert judge("", None, History(failed=FAILED)).problems[0].still is None


@pytest.mark.parametrize(("steps", "kind", "took_over", "words"), [
    ([{"name": "code", "state": "failed"}], "deployment", False, "Couldn't get the code"),
    ([{"name": "build", "state": "failed"}], "deployment", False, "Build failed"),
    ([{"name": "health", "state": "failed"}], "deployment", False, "Didn't start"),
    ([{"name": "live", "state": "failed"}], "made_live", False, "Couldn't go live"),
    ([{"name": "live", "state": "failed"}], "deployment", True, "Didn't answer after it went live"),
    ([{"name": "health", "state": "failed"}], "rollback", False, "Rollback failed"),
    ([{"name": "live", "state": "failed"}], "rollback", True, "Didn't answer after it went live"),
    ([{"name": "code", "state": "failed", "why": "variables"}], "deployment", False, "A variable couldn't be filled in"),
    ([{"name": "build", "state": "failed", "why": "restart"}], "rollback", False, "Interrupted by a restart of the panel"),
    ([], "deployment", False, "Deployment failed"),
    (None, "deployment", False, "Deployment failed"),
])
def test_the_words_for_a_failure(steps, kind, took_over, words):
    assert words_for(steps, kind, took_over=took_over) == words


def test_when_the_parts_are_worth_a_question():
    assert mixed("exited(1), running(9)") and mixed("restarting(1), running(1)")
    assert not any(mixed(said) for said in ("running(10)", "exited(2), created(1)", "restarting(1)", "", None))
