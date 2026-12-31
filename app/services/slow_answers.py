"""Keeps an answer that took long to work out. Pages read themselves again every half a minute, and adding up a
month of a busy team's visitors each time would keep the server busy. What is quick is always worked out anew."""

from collections.abc import Awaitable, Callable, Hashable
from time import monotonic
from typing import Any, TypeVar

T = TypeVar("T")

SLOW = 0.5
KEPT_FOR = 5 * 60

_kept: dict[Hashable, tuple[float, Any]] = {}


async def kept_when_slow(key: Hashable, work: Callable[[], Awaitable[T]]) -> T:
    """``key`` has to name whose answer it is: the team, and everything that was asked. Nobody may change the
    answer afterwards, because the next one gets the same."""
    began = monotonic()
    if key in _kept and _kept[key][0] > began:
        return _kept[key][1]
    answer = await work()
    now = monotonic()
    if now - began > SLOW:
        for old in [k for k, (until, _) in _kept.items() if until <= now]:
            del _kept[old]
        _kept[key] = (now + KEPT_FOR, answer)
    return answer
