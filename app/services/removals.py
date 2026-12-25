"""What else goes when an app is removed together with its data.

A plugin that keeps something about apps asks to be told here, so that removing an app needs to
know no plugin.
"""

from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

# (session, tenant id, stack name)
Forget = Callable[[AsyncSession, str, str], Awaitable[None]]

_told: list[Forget] = []


def when_data_goes(forget: Forget) -> None:
    if forget not in _told:
        _told.append(forget)


async def data_is_gone(session: AsyncSession, tenant_id: str | None, stack: str) -> None:
    for forget in _told:
        await forget(session, tenant_id or "", stack)
