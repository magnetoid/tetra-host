"""Taking back what was begun on the server when the rest failed."""

import asyncio
import logging
from collections.abc import Coroutine

logger = logging.getLogger(__name__)

# asyncio keeps only weak references.
_running: set[asyncio.Task] = set()


async def undo(work: Coroutine[None, None, None]) -> None:
    """To its end, also when whoever waits is cancelled, as a request is when the panel stops. Raises
    nothing of its own: what the person hears is why the rest failed."""

    async def do() -> None:
        try:
            await work
        except Exception:  # noqa: BLE001 — see above
            logger.exception("what was begun couldn't be taken back")

    task = asyncio.get_running_loop().create_task(do())
    _running.add(task)
    task.add_done_callback(_running.discard)
    await asyncio.shield(task)
