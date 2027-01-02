"""The deployments that run in this panel now: starting one, ending one, and the end of the panel."""

import asyncio
from collections.abc import AsyncIterator, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from typing import Any, TypeVar

from sqlalchemy import select

from app.db import session_scope
from app.models.deployment import (
    STATUS_BUILDING,
    STATUS_CANCELLED,
    STATUS_ERROR,
    STATUS_QUEUED,
    STATUS_READY,
    Deployment,
)
from app.services.app_turns import one_at_a_time, somebody_has_the_turn
from app.services.docker_engine import DockerEngineError

T = TypeVar("T")

TERMINAL_STATES = {STATUS_READY, STATUS_ERROR, STATUS_CANCELLED}

# Fire-and-forget background builds must outlive the (per-request) service that
# spawned them. asyncio keeps only a *weak* reference to a task, so without a
# strong ref here a queued deploy/rollback can be garbage-collected mid-build.
# Hold the ref until the task finishes, then drop it.
_background_tasks: set[asyncio.Task] = set()

# Running deploy/rollback tasks by deployment id, and the ids that may still be cancelled.
# A deploy is cancellable while it clones and builds; once the image is built it leaves
# ``_cancellable`` so cancelling can never leave a half-started stack behind. Both maps are
# per-process, which matches the single uvicorn worker the panel runs with.
_deploy_tasks: dict[str, asyncio.Task] = {}
_cancellable: set[str] = set()

# How long a removal waits for a deployment to end.
END_SECONDS = 45.0

# Deployments whose app is being removed. They end without starting anything.
_removed: set[str] = set()

# The panel is stopping. What was running stays as it is in the database, so that the next start
# finds it (``recovery.py``), instead of being recorded as cancelled or failed.
_leaving = False


class AppRemoved(Exception):
    """The app was removed while it was being deployed."""


def start(coro: Coroutine, *, deployment_id: str | None = None, cancellable: bool = False) -> None:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    if deployment_id is not None:
        _deploy_tasks[deployment_id] = task
        if cancellable:
            _cancellable.add(deployment_id)

        def _forget(_task: asyncio.Task) -> None:
            _deploy_tasks.pop(deployment_id, None)
            _cancellable.discard(deployment_id)
            _removed.discard(deployment_id)

        task.add_done_callback(_forget)


def task_of(deployment_id: str) -> asyncio.Task | None:
    return _deploy_tasks.get(deployment_id)


def may_be_cancelled(deployment_id: str) -> bool:
    return deployment_id in _cancellable


def too_late_to_cancel(deployment_id: str) -> None:
    """Its version starts now."""
    _cancellable.discard(deployment_id)


def is_removed(deployment_id: str) -> bool:
    """Whether the app of this deployment is being removed."""
    return deployment_id in _removed


def panel_stops() -> bool:
    return _leaving


def ends_with_app(deployment_id: str) -> Callable[[], None]:
    """Raises once the app of this deployment is being removed."""
    def check() -> None:
        if is_removed(deployment_id):
            raise AppRemoved

    return check


async def to_the_end(work: Coroutine[Any, Any, T]) -> T:
    """For what a deployment does with the database. One that is cancelled meanwhile ends after it: a read that
    is broken off can keep SQLite locked, and then not even the cancelling can be saved."""
    task = asyncio.ensure_future(work)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait({task})
        if not task.cancelled():
            task.exception()  # Looked at, so that nobody warns about it.
        raise


async def write_down(deployment_id: str, log: Sequence[str], *, status: str | None = None, **fields: Any) -> None:
    """Saves how far a deployment is. Nothing once the panel stops: see ``_leaving``."""
    if panel_stops():
        return
    async with session_scope() as session:
        deployment = await session.get(Deployment, deployment_id)
        if deployment is None:
            return
        if status:
            deployment.status = status
        for key, value in fields.items():
            setattr(deployment, key, value)
        deployment.log = "\n".join(log)


def mark_cancelled(deployment: Deployment, reason: str) -> None:
    deployment.status = STATUS_CANCELLED
    deployment.error = "Cancelled by user."
    line = f"✗ cancelled — {reason}"
    deployment.log = f"{deployment.log}\n{line}" if deployment.log else line


async def leave_deployments() -> None:
    """Call while the panel stops, before the database closes."""
    global _leaving
    _leaving = True
    tasks = set(_background_tasks)
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.wait(tasks, timeout=10)


def accept_deployments() -> None:
    global _leaving
    _leaving = False


async def stop_deployments(tenant_id: str | None, project: str) -> None:
    """The app or preview is being removed. Returns once none of its deployments runs any more, so
    that the removal has the last word on what stays. Call with nothing written in a session:
    a deployment that ends writes too. One that builds is cancelled, one that starts a version is
    waited for, and when that takes too long nothing may be removed."""
    loop = asyncio.get_running_loop()
    until = loop.time() + END_SECONDS
    marked: set[str] = set()
    while running := await _running(tenant_id, project):
        tasks = {i: _deploy_tasks[i] for i in running if i in _deploy_tasks}
        _removed.update(tasks)
        marked.update(tasks)
        for i, task in tasks.items():
            if i in _cancellable:
                _cancellable.discard(i)
                task.cancel()
        if tasks:
            _, late = await asyncio.wait(tasks.values(), timeout=max(0.0, until - loop.time()))
            if late:
                _removed.difference_update(marked)
                raise DockerEngineError(
                    message=f"{project} is still being deployed. Try again in a minute.", code=409
                )
        async with session_scope() as session:
            for i in running:
                row = await session.get(Deployment, i)
                # Without a task, or cancelled before its first step: nobody else ends it.
                if row and row.status not in TERMINAL_STATES:
                    mark_cancelled(row, "the app was removed")


@asynccontextmanager
async def nothing_deploys(tenant_id: str | None, project: str) -> AsyncIterator[None]:
    """For who removes an app or a preview, until that is saved. What a push starts meanwhile waits
    for its turn, and ends when the app is gone by then."""
    await stop_deployments(tenant_id, project)
    # Never while holding the turn: a deployment that can't be cancelled any more needs it to end.
    until = asyncio.get_running_loop().time() + END_SECONDS
    while somebody_has_the_turn(project):
        if asyncio.get_running_loop().time() > until:
            raise DockerEngineError(message=f"{project} is busy. Try again in a minute.", code=409)
        await asyncio.sleep(0.1)
        await stop_deployments(tenant_id, project)
    async with one_at_a_time(project):
        yield


async def refuse_removed(deployment_id: str) -> None:
    """The app may have been removed while its deployment waited for its turn."""
    async with session_scope() as session:
        row = await session.get(Deployment, deployment_id)
        if row is not None and row.removed_at is not None:
            raise AppRemoved


async def _running(tenant_id: str | None, project: str) -> list[str]:
    async with session_scope() as session:
        return list(
            await session.scalars(
                select(Deployment.id).where(
                    Deployment.tenant_id == (tenant_id or ""), Deployment.project == project,
                    Deployment.status.in_((STATUS_QUEUED, STATUS_BUILDING)),
                )
            )
        )
