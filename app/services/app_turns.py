"""Who may change an app that runs: deployments of it and restores of its data, one at a time.

A deployment that comes during a restore waits for its end. Started on half of its data, an app
could spoil the rest. What is being installed is recorded before Docker is done with it, so it can
be seen, but nobody may change or remove it yet.
"""

import asyncio
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from weakref import WeakValueDictionary

from app.services.docker_engine import DockerEngineError

_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
_restored: set[str] = set()
_installed: Counter[str] = Counter()
_still: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
_filled: set[str] = set()
_read: set[str] = set()
_volumes: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
_pressed: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


@asynccontextmanager
async def one_at_a_time(stack: str) -> AsyncIterator[None]:
    lock = _locks.get(stack)
    if lock is None:
        lock = _locks[stack] = asyncio.Lock()
    async with lock:
        yield


def somebody_has_the_turn(stack: str) -> bool:
    lock = _locks.get(stack)
    return lock is not None and lock.locked()


@asynccontextmanager
async def standing_still(stack: str) -> AsyncIterator[None]:
    """For who stops or pauses an app to read its files, and wakes it again: a backup, or a
    deployment that copies them. A turn of its own, because a restore makes a backup while it has
    the other one. Who needs both takes this one last."""
    lock = _still.get(stack)
    if lock is None:
        lock = _still[stack] = asyncio.Lock()
    async with lock:
        yield


@asynccontextmanager
async def volumes_change(stack: str) -> AsyncIterator[None]:
    """For who changes or deletes a volume of an app, until it is saved. Taken after
    ``one_at_a_time`` by who needs both; a change alone doesn't wait for a deployment."""
    lock = _volumes.get(stack)
    if lock is None:
        lock = _volumes[stack] = asyncio.Lock()
    async with lock:
        yield


def stands_still(stack: str) -> bool:
    lock = _still.get(stack)
    return lock is not None and lock.locked()


def all_standing_still() -> set[str]:
    return {stack for stack, lock in list(_still.items()) if lock.locked()}


@contextmanager
def being_filled(stack: str) -> Iterator[None]:
    """Its files are copied into a volume, and what starts it now would write past the copy."""
    _filled.add(stack)
    try:
        yield
    finally:
        _filled.discard(stack)


@contextmanager
def being_read(stack: str) -> Iterator[None]:
    """A backup has it paused to read its files, and what wakes it now would write into them."""
    _read.add(stack)
    try:
        yield
    finally:
        _read.discard(stack)


def refused_while_deployed(stack: str) -> DockerEngineError:
    return DockerEngineError(f"{stack} is being deployed. Try again when that is done.", 409)


def refuse_while_filled(stack: str) -> None:
    if stack in _filled:
        raise refused_while_deployed(stack)


@asynccontextmanager
async def button_works(stack: str, deployed: Callable[[], Awaitable[bool]]) -> AsyncIterator[None]:
    """Start, stop or restart, until Docker is done with it. Refused as soon as a deployment of the
    app waits, and while it is restored or a backup reads its files. That is asked again when it is
    this button's turn. What was pressed before is waited for by the others, with
    ``no_button_works``. A button waits for none of them, so nobody waits forever."""
    async def refuse() -> None:
        refuse_while_restored(stack)
        if stack in _filled or await deployed():
            raise refused_while_deployed(stack)
        if stack in _read:
            raise DockerEngineError(
                f"A backup of {stack} is reading its files. Try again when that is done.", 409
            )

    await refuse()
    lock = _pressed.get(stack)
    if lock is None:
        lock = _pressed[stack] = asyncio.Lock()
    async with lock:
        await refuse()
        yield


async def no_button_works(stack: str) -> None:
    """For who made ``button_works`` refuse: waits for the one that came before."""
    if (lock := _pressed.get(stack)) is not None:
        async with lock:
            pass


def refuse_while_deployed(stack: str) -> None:
    """From the moment a deployment has its turn. One that is still building doesn't count."""
    refuse_while_filled(stack)
    if somebody_has_the_turn(stack):
        raise refused_while_deployed(stack)


@asynccontextmanager
async def being_restored(stack: str) -> AsyncIterator[None]:
    async with one_at_a_time(stack):
        _restored.add(stack)
        try:
            await no_button_works(stack)
            yield
        finally:
            _restored.discard(stack)


@contextmanager
def being_installed(stack: str) -> Iterator[None]:
    """A template or a database that starts for the first time, until it runs or is gone again. Its
    clearing goes on when whoever asked for it has long had the answer, so each is counted."""
    _installed[stack] += 1
    try:
        yield
    finally:
        _installed[stack] -= 1
        if not _installed[stack]:
            del _installed[stack]


def is_being_installed(stack: str) -> bool:
    return stack in _installed


def is_being_restored(stack: str) -> bool:
    return stack in _restored


def refuse_while_restored(stack: str) -> None:
    """For what somebody presses and expects to happen at once."""
    if stack in _restored:
        raise DockerEngineError(f"{stack} is being restored. Try again when that is done.", 409)


def refuse_while_installed(stack: str) -> None:
    if stack in _installed:
        raise DockerEngineError(f"{stack} is being installed. Try again when that is done.", 409)
