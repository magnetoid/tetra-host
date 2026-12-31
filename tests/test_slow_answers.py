"""What takes long to work out isn't worked out again for a while."""

import asyncio

import pytest

from app.services import slow_answers


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(slow_answers, "monotonic", lambda: now[0])
    monkeypatch.setattr(slow_answers, "_kept", {})
    monkeypatch.setattr(slow_answers, "KEPT_FOR", 300)
    return now


def ask(clock, key, takes: float, answer):
    async def work():
        clock[0] += takes
        return answer

    return asyncio.run(slow_answers.kept_when_slow(key, work))


def test_a_slow_answer_is_kept_for_five_minutes(clock):
    assert ask(clock, ("a",), 2, "first") == "first"
    clock[0] += 299
    assert ask(clock, ("a",), 2, "second") == "first"
    clock[0] += 1
    assert ask(clock, ("a",), 2, "third") == "third"


def test_a_quick_one_is_always_new(clock):
    assert ask(clock, ("a",), 0.4, "first") == "first"
    assert ask(clock, ("a",), 0.4, "second") == "second"


def test_every_question_has_its_own_and_old_ones_go(clock):
    ask(clock, ("acme", "7d"), 2, "ours")
    assert ask(clock, ("other", "7d"), 2, "theirs") == "theirs"
    assert ask(clock, ("acme", "30d"), 2, "month") == "month"
    clock[0] += 400
    ask(clock, ("acme", "24h"), 2, "day")
    assert list(slow_answers._kept) == [("acme", "24h")]
