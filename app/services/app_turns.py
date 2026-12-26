"""Who may change an app that runs: deployments of it and restores of its data, one at a time.

A deployment that comes during a restore waits for its end. Started on half of its data, an app
could spoil the rest. What is being installed is recorded before Docker is done with it, so it can
be seen, but nobody may change or remove it yet.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from weakref import WeakValueDictionary

from app.services.docker_engine import DockerEngineError

_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
_restored: set[str] = set()
_installed: set[str] = set()


@asynccontextmanager
async def one_at_a_time(stack: str) -> AsyncIterator[None]:
    lock = _locks.get(stack)
    if lock is None:
        lock = _locks[stack] = asyncio.Lock()
    async with lock:
        yield


@asynccontextmanager
async def being_restored(stack: str) -> AsyncIterator[None]:
    async with one_at_a_time(stack):
        _restored.add(stack)
        try:
            yield
        finally:
            _restored.discard(stack)


@contextmanager
def being_installed(stack: str) -> Iterator[None]:
    """A template or a database that starts for the first time."""
    _installed.add(stack)
    try:
        yield
    finally:
        _installed.discard(stack)


def is_being_installed(stack: str) -> bool:
    return stack in _installed


def refuse_while_restored(stack: str) -> None:
    """For what somebody presses and expects to happen at once."""
    if stack in _restored:
        raise DockerEngineError(f"{stack} is being restored. Try again when that is done.", 409)


def refuse_while_installed(stack: str) -> None:
    if stack in _installed:
        raise DockerEngineError(f"{stack} is being installed. Try again when that is done.", 409)
