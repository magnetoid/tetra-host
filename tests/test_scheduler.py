"""The loop that starts what is due: cron jobs, database backups and uptime checks."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.modules.analytics import counting
from app.modules.apps import popular, unfinished
from app.modules.apps import upkeep as apps_upkeep
from app.modules.backups import nightly
from app.modules.billing import measuring
from app.modules.crowdsec import watching
from app.modules.databases import service as databases
from app.modules.domains import upkeep as domains_upkeep
from app.modules.importers import service as importers
from app.services import outbox, scheduler
from app.services.http import ProviderAPIError


async def _nothing(*_, **__) -> int:
    return 0


class Clock(datetime):
    """Goes on only when somebody sleeps, or as long as a test says something took."""

    at: datetime

    @classmethod
    def now(cls, tz=None):
        return cls.at


@pytest.fixture
def loop(monkeypatch):
    """The loop from 02:57:30 to ``until``, with everything it does replaced by nothing."""
    for module, name in (
        (nightly, "tick"), (counting, "count_new"), (unfinished, "take_back_unfinished"),
        (apps_upkeep, "keep_installed_templates_up"), (domains_upkeep, "log_requests_of_own_domains"),
        (scheduler, "run_due_jobs"), (scheduler, "run_database_backups"), (scheduler, "run_uptime_checks"),
        (scheduler, "add_up_visits"), (outbox, "send_due"),
    ):
        monkeypatch.setattr(module, name, _nothing)
    monkeypatch.setattr(measuring, "tick", lambda _now: None)
    monkeypatch.setattr(watching, "tick", lambda _now: None)
    monkeypatch.setattr(scheduler, "DockerEngine", lambda **_: SimpleNamespace(let_router_in_everywhere=_nothing))
    monkeypatch.setattr(scheduler, "datetime", Clock)
    Clock.at = datetime(2026, 1, 1, 2, 57, 30, tzinfo=UTC)
    real_sleep = asyncio.sleep

    def run(until: datetime) -> None:
        async def sleep(seconds: float) -> None:
            Clock.at += timedelta(seconds=seconds)
            for _ in range(5):
                await real_sleep(0)  # What runs beside the loop gets on with it.
            if Clock.at > until:
                raise asyncio.CancelledError

        monkeypatch.setattr(scheduler, "asyncio", SimpleNamespace(**{**vars(asyncio), "sleep": sleep}))
        state = SimpleNamespace(uptime_checks_enabled=True, http_client=None)

        async def main():
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(scheduler.scheduler_loop(SimpleNamespace(state=state)), 5)

        asyncio.run(main())

    return run


def _at(hour: int, minute: int) -> datetime:
    return datetime(2026, 1, 1, hour, minute, tzinfo=UTC)


@pytest.mark.parametrize("name", ["run_database_backups", "run_due_jobs"])
def test_no_minute_is_left_out_when_a_tick_takes_long(loop, monkeypatch, name):
    seen: list[datetime] = []

    async def due(*args) -> int:
        seen.extend(a for a in args if isinstance(a, datetime))
        return 0

    async def slow(*_) -> int:
        Clock.at += timedelta(seconds=70)
        return 7

    monkeypatch.setattr(scheduler, name, due)
    monkeypatch.setattr(counting, "count_new", slow)
    monkeypatch.setattr(scheduler, "run_uptime_checks", slow)
    loop(_at(3, 6))
    assert seen[:6] == [_at(2, 58) + timedelta(minutes=n) for n in range(6)]


def test_slow_sites_dont_hold_up_the_loop(loop, monkeypatch):
    seen: list[datetime] = []
    rounds: list[str] = []

    async def due(*minutes) -> int:
        seen.extend(minutes)
        return 0

    async def never_answers() -> int:
        rounds.append("began")
        try:
            await asyncio.Event().wait()
        finally:
            rounds.append("ended")

    monkeypatch.setattr(scheduler, "run_database_backups", due)
    monkeypatch.setattr(scheduler, "run_uptime_checks", never_answers)
    loop(_at(3, 2))
    assert seen == [_at(2, 58) + timedelta(minutes=n) for n in range(5)]
    # One round at a time, and none is left when the panel stops.
    assert rounds == ["began", "ended"]


def test_a_long_pause_is_made_up_for_an_hour_back():
    minutes = scheduler._minutes_since(_at(1, 0), _at(6, 0))
    assert (len(minutes), minutes[0], minutes[-1]) == (60, _at(5, 1), _at(6, 0))
    assert scheduler._minutes_since(_at(3, 0), _at(3, 0)) == []
    assert scheduler._minutes_since(_at(3, 0), _at(2, 0)) == []


def test_what_was_cut_off_is_found_before_the_panel_answers(monkeypatch):
    """Otherwise an install, a restore or an import of this minute would be taken for one of them."""
    seen, passed = [], []

    def saw(name, answer=None):
        async def work(*_):
            seen.append(name)
            return answer

        return work

    async def beside(_app, cut_off):
        passed.append(cut_off)

    monkeypatch.setattr(databases, "mark_interrupted_operations", saw("databases"))
    monkeypatch.setattr(unfinished, "unfinished_installs", saw("installs", {"r1"}))
    monkeypatch.setattr(importers, "recover_interrupted", saw("imports"))
    monkeypatch.setattr(nightly, "recover", lambda: seen.append("backups"))
    monkeypatch.setattr(scheduler, "scheduler_loop", beside)

    async def go():
        app = SimpleNamespace(state=SimpleNamespace())
        await scheduler.start_scheduler(app)
        assert sorted(seen) == ["backups", "databases", "imports", "installs"] and passed == []
        await app.state._scheduler_task

    asyncio.run(go())
    assert passed == [{"r1"}]


def test_an_install_docker_cant_clear_doesnt_hold_up_the_rest(loop, monkeypatch):
    ticks = []

    async def never(*_):
        await asyncio.Event().wait()

    async def tick(minute, _client):
        ticks.append(minute)

    monkeypatch.setattr(unfinished, "take_back_unfinished", never)
    monkeypatch.setattr(nightly, "tick", tick)
    loop(_at(3, 0))
    assert ticks


def test_the_panel_starts_when_nothing_can_be_put_right(monkeypatch):
    async def broken(*_):
        raise RuntimeError("no")

    def broken_too():
        raise RuntimeError("no")

    for module, name in (
        (databases, "mark_interrupted_operations"), (unfinished, "unfinished_installs"),
        (importers, "recover_interrupted"),
    ):
        monkeypatch.setattr(module, name, broken)
    monkeypatch.setattr(nightly, "recover", broken_too)
    monkeypatch.setattr(scheduler, "scheduler_loop", _nothing)

    async def go():
        app = SimpleNamespace(state=SimpleNamespace())
        await scheduler.start_scheduler(app)
        await app.state._scheduler_task

    asyncio.run(go())


def test_the_loop_sends_mail_every_minute(loop, monkeypatch):
    rounds = []

    async def send_due():
        rounds.append(scheduler.datetime.now())

    monkeypatch.setattr(outbox, "send_due", send_due)
    loop(_at(3, 0))
    assert len(rounds) == 3


def test_what_is_popular_is_counted_beside_the_loop_once_an_hour(loop, monkeypatch):
    counted: list[datetime] = []

    async def count(_http, now: datetime) -> bool:
        counted.append(now)
        raise ProviderAPIError("GitHub", "No answer.")

    monkeypatch.setattr(popular, "count_when_due", count)
    loop(_at(5, 0))
    assert [(at.hour, at.minute) for at in counted] == [(3, 47), (4, 47)]
