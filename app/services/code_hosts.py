"""Who gives the code of an app that isn't simply read from an address.

A plugin that connects the panel to a place with code adds itself here. The core asks it for a way
in before every build, so that deploying an app needs to know no plugin. It is asked also while it
is switched off, and then refuses with the reason.
"""

from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True, slots=True)
class WayIn:
    """Where the code is right now, and what opens it for a while."""

    address: str
    token: str = field(repr=False)


class CodeHost(Protocol):
    async def uses(self, session: AsyncSession, tenant_id: str, app: str) -> bool:
        """Whether this app's code comes through here."""
        ...

    async def way_in(self, tenant_id: str, app: str) -> WayIn:
        """Raises a ``BuildError`` that people can read. No session is open meanwhile."""
        ...

    async def source_changed(
        self, session: AsyncSession, tenant_id: str, app: str, repository: str, branch: str
    ) -> None:
        """Somebody saved another repository or branch in the app's settings."""
        ...

    async def app_gone(self, session: AsyncSession, tenant_id: str, app: str) -> None:
        """The app was removed, or a new one takes its name."""
        ...


_hosts: list[CodeHost] = []


def add_host(host: CodeHost) -> None:
    if host not in _hosts:
        _hosts.append(host)


async def host_of(session: AsyncSession, tenant_id: str | None, app: str) -> CodeHost | None:
    for host in _hosts:
        if await host.uses(session, tenant_id or "", app):
            return host
    return None


async def source_changed(
    session: AsyncSession, tenant_id: str | None, app: str, repository: str, branch: str
) -> None:
    for host in _hosts:
        await host.source_changed(session, tenant_id or "", app, repository, branch)


async def app_gone(session: AsyncSession, tenant_id: str | None, app: str) -> None:
    for host in _hosts:
        await host.app_gone(session, tenant_id or "", app)
