import asyncio
from collections import defaultdict, deque
from dataclasses import dataclass
from time import monotonic

_TIDY_EVERY_SECONDS = 60


@dataclass(slots=True, frozen=True)
class RateLimitDecision:
    allowed: bool
    retry_after_seconds: int
    remaining: int
    # Which one this was, for ``give_back``.
    counted_at: float = 0.0


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()
        self._longest_window = 0
        self._tidied_at = monotonic()

    async def check(self, key: str, limit: int, window_seconds: int) -> RateLimitDecision:
        now = monotonic()
        async with self._lock:
            self._longest_window = max(self._longest_window, window_seconds)
            self._forget_old(now)
            bucket = self._buckets[key]
            while bucket and bucket[0] <= now - window_seconds:
                bucket.popleft()

            if len(bucket) >= limit:
                retry_after = max(1, int(window_seconds - (now - bucket[0])))
                return RateLimitDecision(
                    allowed=False,
                    retry_after_seconds=retry_after,
                    remaining=0,
                )

            bucket.append(now)
            remaining = max(0, limit - len(bucket))
            return RateLimitDecision(
                allowed=True,
                retry_after_seconds=0,
                remaining=remaining,
                counted_at=now,
            )

    async def give_back(self, key: str, counted_at: float) -> None:
        """Take back that one, because it turned out not to count. Others that came meanwhile stay."""
        async with self._lock:
            bucket = self._buckets.get(key)
            if bucket and counted_at in bucket:
                bucket.remove(counted_at)
            if not bucket:
                self._buckets.pop(key, None)

    def _forget_old(self, now: float) -> None:
        """Keys can be anything somebody types, so those that are over must not pile up."""
        if now - self._tidied_at < _TIDY_EVERY_SECONDS:
            return
        self._tidied_at = now
        before = now - self._longest_window
        for key in [k for k, times in self._buckets.items() if not times or times[-1] <= before]:
            del self._buckets[key]
