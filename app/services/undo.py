"""Taking back what was begun on the server when the rest failed."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.services.app_turns import being_installed

logger = logging.getLogger(__name__)

AGAIN_SECONDS = 60

# asyncio keeps only weak references.
_running: set[asyncio.Task] = set()


async def until_gone(
    stack: str, take_back: Callable[[], Awaitable[None]], *, tried: asyncio.Future[bool] | None = None
) -> None:
    """Again and again, however long Docker doesn't answer. The name stays taken for as long as
    something may be left under it, and nobody can use what is there: what people put into it would
    go with it."""
    with being_installed(stack):
        while True:
            try:
                await take_back()
                if tried is not None and not tried.done():
                    tried.set_result(True)
                return
            except Exception as exc:  # noqa: BLE001 — whatever it is, it isn't gone yet
                logger.warning("'%s' couldn't be taken back, it is tried again: %s", stack, exc)
            finally:
                if tried is not None and not tried.done():
                    tried.set_result(False)
            await asyncio.sleep(AGAIN_SECONDS)


async def undo(stack: str, take_back: Callable[[], Awaitable[None]]) -> bool:
    """Returns after the first try whether that was enough, and goes on by itself when it wasn't. It isn't ended when
    whoever waits is cancelled, as a request is when the panel stops. Raises nothing of its own: what
    the person hears is why the rest failed."""
    loop = asyncio.get_running_loop()
    tried = loop.create_future()
    task = loop.create_task(until_gone(stack, take_back, tried=tried))
    _running.add(task)
    task.add_done_callback(_running.discard)
    # Who is cancelled here doesn't take the answer from the task.
    return await asyncio.shield(tried)
