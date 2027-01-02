"""A deployment's log, sent to the browser while it grows."""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from time import monotonic

from fastapi import Request

from app.db import session_scope
from app.modules.deploys.records import deployment_of
from app.modules.deploys.running import TERMINAL_STATES
from app.services.reach import still_may_follow

# An open log ends at most this long after its person may no longer see it.
ASK_AGAIN_SECONDS = 60

# fetch() -> (status, log_text) for the deployment, or None if it is gone/inaccessible.
DeploymentFetch = Callable[[], Awaitable[tuple[str, str] | None]]


def stream_log(
    tenant_id: str | None, deployment_id: str, request: Request, *, person_id: str
) -> AsyncIterator[str]:
    """The log of one of the team's deployments. Each look has its own session: the request's
    can't be held for as long as this lasts. Whether the person may still see it is asked now and then."""
    asked = monotonic()

    async def fetch() -> tuple[str, str] | None:
        nonlocal asked
        async with session_scope() as session:
            if monotonic() - asked >= ASK_AGAIN_SECONDS:
                if not await still_may_follow(session, person_id, deployment_id):
                    return None
                asked = monotonic()
            deployment = await deployment_of(session, tenant_id, deployment_id)
            return (deployment.status, deployment.log) if deployment else None

    return stream_deploy_log_events(fetch, request)


def _sse_event(event: str, data: object) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def stream_deploy_log_events(
    fetch: DeploymentFetch,
    request: Request,
    *,
    poll_interval: float = 1.0,
    max_seconds: float = 900.0,
    ping_every: float = 15.0,
) -> AsyncIterator[str]:
    """Poll a native deployment via ``fetch`` and emit incremental SSE events.

    The Deployment row carries a growing newline-joined log, so each poll diffs by line
    count and emits new lines + status transitions, terminating on a terminal status,
    client disconnect, or the safety timeout. ``fetch`` returns ``(status, log)`` or
    ``None`` when the deployment is missing/not owned by the caller. After ``ping_every``
    seconds without news it sends a comment, which readers skip, so that nobody on the way
    takes the connection for a dead one.
    """
    sent_lines = 0
    last_status: str | None = None
    elapsed = 0.0
    quiet = 0.0
    while True:
        if await request.is_disconnected():
            return
        current = await fetch()
        if current is None:
            yield _sse_event("error", {"message": "Deployment not found."})
            return
        status_value, log_text = current
        if status_value != last_status:
            last_status = status_value
            quiet = 0.0
            yield _sse_event("status", {"status": status_value})
        lines = log_text.split("\n") if log_text else []
        if len(lines) > sent_lines:
            for line in lines[sent_lines:]:
                yield _sse_event("log", line)
            sent_lines = len(lines)
            quiet = 0.0
        if status_value in TERMINAL_STATES:
            yield _sse_event("done", {"status": status_value})
            return
        if quiet >= ping_every:
            quiet = 0.0
            yield ": ping\n\n"
        await asyncio.sleep(poll_interval)
        elapsed += poll_interval
        quiet += poll_interval
        if elapsed >= max_seconds:
            yield _sse_event("done", {"status": status_value, "timeout": True})
            return
