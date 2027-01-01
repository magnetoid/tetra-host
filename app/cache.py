import asyncio
from dataclasses import dataclass
from time import monotonic
from typing import Awaitable, Callable, Generic, TypeVar

T = TypeVar("T")


@dataclass(slots=True)
class CacheEntry(Generic[T]):
    value: T
    expires_at: float


class TTLCache:
    def __init__(self) -> None:
        self._entries: dict[str, CacheEntry[object]] = {}
        self._lock = asyncio.Lock()
        # Questions of ``ask`` on their way, and the failures it keeps.
        self._asked: dict[str, asyncio.Task[object]] = {}
        self._failed: dict[str, CacheEntry[Exception]] = {}

    async def get(self, key: str) -> object | None:
        async with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if entry.expires_at <= monotonic():
                self._entries.pop(key, None)
                return None
            return entry.value

    async def set(self, key: str, value: object, ttl_seconds: int) -> None:
        async with self._lock:
            self._entries[key] = CacheEntry(value=value, expires_at=monotonic() + ttl_seconds)

    async def delete(self, key: str) -> None:
        async with self._lock:
            self._entries.pop(key, None)
            self._failed.pop(key, None)
            # What is on its way was asked before the change, so it isn't kept.
            self._asked.pop(key, None)

    async def ask(
        self,
        key: str,
        ttl_seconds: int,
        question: Callable[[], Awaitable[T]],
        *,
        keep: type[Exception],
        failed_seconds: int | None = None,
    ) -> T:
        """Like ``get_or_set``, for somebody who may be slow or silent: those who ask at the same
        time share one question, and a failure of the kind ``keep`` is the answer for as long as
        an answer would be, or ``failed_seconds``. Whoever stops waiting doesn't end the question for the others."""
        cached = await self.get(key)
        if cached is not None:
            return cached  # type: ignore[return-value]
        failed = self._failed.get(key)
        if failed is not None and failed.expires_at > monotonic():
            raise failed.value.with_traceback(None)
        task = self._asked.get(key)
        if task is None:
            task = asyncio.create_task(
                self._answer(key, ttl_seconds, question, keep, failed_seconds or ttl_seconds)
            )
            # Python complains about a failure that nobody waits for any more.
            task.add_done_callback(lambda done: done.cancelled() or done.exception())
            self._asked[key] = task
        return await asyncio.shield(task)  # type: ignore[return-value]

    async def _answer(
        self, key: str, ttl_seconds: int, question: Callable[[], Awaitable[T]], keep: type[Exception],
        failed_seconds: int,
    ) -> T:
        me = asyncio.current_task()
        try:
            value = await question()
            async with self._lock:
                if self._asked.get(key) is me:
                    self._entries[key] = CacheEntry(value=value, expires_at=monotonic() + ttl_seconds)
            return value
        except keep as exc:
            if self._asked.get(key) is me:
                self._failed[key] = CacheEntry(value=exc, expires_at=monotonic() + failed_seconds)
            raise
        finally:
            if self._asked.get(key) is me:
                del self._asked[key]

    async def get_or_set(
        self,
        key: str,
        ttl_seconds: int,
        factory: Callable[[], Awaitable[T]],
    ) -> T:
        cached = await self.get(key)
        if cached is not None:
            return cached  # type: ignore[return-value]

        value = await factory()
        await self.set(key, value, ttl_seconds)
        return value
