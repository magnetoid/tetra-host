"""Two who do something at the same moment, each with a connection of their own."""

import asyncio

from app.db import session_scope


async def at_once(*works):
    """The results, or the exceptions, in the order of the works. Each work is given a session, which is saved when
    it ends. They take turns at every question to the database, so what one checks the other can still change."""
    ready = asyncio.Barrier(len(works))

    async def one(work):
        async with session_scope() as session:
            await session.connection()  # Connecting takes longer than a question.
            await ready.wait()
            return await work(session)

    return await asyncio.gather(*(one(work) for work in works), return_exceptions=True)
