"""Asking public DNS, with ``dig``, which the servers have anyway."""

import asyncio
from collections.abc import Awaitable, Callable

# (kind of record, name) -> what DNS answers, without quotes. Empty when there is no such record.
Resolver = Callable[[str, str], Awaitable[list[str]]]

_PATIENCE = 3.0


class DnsSilent(Exception):
    """No answer, which says nothing about the record."""


async def look_up(kind: str, name: str) -> list[str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            "dig", "+short", "+time=2", "+tries=1", kind, name,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as exc:
        raise DnsSilent from exc
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), _PATIENCE)
    except TimeoutError as exc:
        raise DnsSilent from exc
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode != 0:
        raise DnsSilent
    lines = (line.strip().strip('"') for line in out.decode("utf-8", "replace").splitlines())
    return [line for line in lines if line and not line.startswith(";")]
