"""How a service is. One rule for the list, the map, Projects, a team's page, the CLI and AI apps."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Deployment
from app.models.deployment import (
    BUILDER_TEMPLATE,
    KIND_ROLLBACK,
    STATUS_BUILDING,
    STATUS_CANCELLED,
    STATUS_ERROR,
    STATUS_QUEUED,
    went_live,
)
from app.services.docker_engine import StackPart
from app.times import aware

State = Literal["running", "stopped", "unknown"]
Busy = Literal["restoring", "starting", "deploying"]

CRASHES = "Keeps crashing"
STANDS_STILL = "Stands still since its backup"

_FAILED = {
    "code": "Couldn't get the code", "build": "Build failed", "health": "Didn't start",
    "live": "Couldn't go live",
    "prepare": "Couldn't be installed", "download": "Couldn't be downloaded",
    "start": "Couldn't be started", "check": "Didn't keep running",
}
_WHY = {
    "variables": "A variable couldn't be filled in",
    "restart": "Interrupted by a restart of the panel",
}
# How a part ended that was asked to: by its own end, by Ctrl+C, by `docker stop`.
_FINE, _ASKED = 0, (130, 143)


@dataclass(frozen=True, slots=True)
class Problem:
    what: str
    at: datetime | None = None
    # The deployment that failed, if it was one.
    deployment: str = ""
    # When the version was deployed that runs all the same.
    still: datetime | None = None


@dataclass(frozen=True, slots=True)
class Failed:
    """The newest deployment of an app, when it failed."""

    id: str
    what: str
    at: datetime
    took_over: bool


@dataclass(frozen=True, slots=True)
class Coming:
    """A deployment that waits or works."""

    deployment: str
    # Until its image is built. A rollback builds none, nor does an app from the marketplace.
    can_cancel: bool


@dataclass(frozen=True, slots=True)
class History:
    """What the deployments of an app say. Databases have none."""

    # Of several the one that was asked for last.
    coming: Coming | None = None
    live_since: datetime | None = None
    # When the version that is live was deployed. It may have come back since.
    live_from: datetime | None = None
    failed: Failed | None = None


@dataclass(frozen=True, slots=True)
class Judged:
    state: State
    busy: Busy | None = None
    # Nothing of it runs, because it keeps stopping.
    crashing: bool = False
    problems: tuple[Problem, ...] = field(default=())


def _words(said: str) -> set[str]:
    """``exited(1), running(9)`` without the numbers."""
    return {word for part in said.split(",") if (word := re.sub(r"\(\d+\)", "", part).strip())}


def mixed(said: str | None) -> bool:
    """Some of it runs and some doesn't, so which one is worth a question."""
    words = _words(said or "")
    return len(words) > 1 and "running" in words


def judge(
    said: str | None, parts: Sequence[StackPart] | None, history: History, *,
    pausing: bool = False, busy: Busy | None = None,
) -> Judged:
    """``said`` is Docker's word for the stack: empty when it isn't there, ``None`` when Docker
    didn't answer. ``parts`` are only needed when that is ``mixed``. ``pausing``: a backup reads its
    files right now."""
    words = _words(said or "")
    runs = "running" in words or (pausing and "paused" in words)
    crashing = not runs and "restarting" in words
    state: State = "unknown" if said is None else "running" if runs else "stopped"
    if busy:
        return Judged(state, busy, crashing)
    problems = []
    if crashing:
        problems.append(Problem(CRASHES))
    elif not runs and "paused" in words:
        problems.append(Problem(STANDS_STILL))
    if failed := history.failed:
        problems.append(Problem(
            failed.what, failed.at, failed.id,
            history.live_from if runs and not failed.took_over else None,
        ))
    if runs and parts:
        problems += _of_parts(parts, pausing)
    return Judged(state, None, crashing, tuple(problems))


def _of_parts(parts: Sequence[StackPart], pausing: bool) -> list[Problem]:
    found = []
    for name, how in how_parts_are(parts).items():
        if how == "crashing":
            found.append(Problem(f"{name} keeps crashing"))
        elif how == "failed":
            found.append(Problem(f"{name} stopped with an error"))
        elif how == "paused" and not pausing:
            found.append(Problem(f"{name} stands still since its backup"))
    return found


HowPart = Literal["running", "crashing", "paused", "failed", "finished", "stopped", "unknown"]
# A part with several containers is as the first of these that one of them is.
_BEST: tuple[HowPart, ...] = ("running", "crashing", "paused", "failed", "finished", "stopped", "unknown")


def how_parts_are(parts: Sequence[StackPart]) -> dict[str, HowPart]:
    of: dict[str, set[HowPart]] = defaultdict(set)
    for part in parts:
        of[part.name].add(_how(part))
    return {name: next(how for how in _BEST if how in of[name]) for name in sorted(of)}


def _how(part: StackPart) -> HowPart:
    if not part.state:
        return "unknown"
    if part.state in ("running", "paused"):
        return part.state
    if part.state == "restarting":
        return "crashing"
    if part.state == "dead":
        return "failed"
    if part.state != "exited" or part.exit_code is None or part.exit_code in _ASKED:
        return "stopped"
    return "finished" if part.exit_code == _FINE else "failed"


def words_for(steps: Sequence[dict] | None, kind: str, *, took_over: bool) -> str:
    """What to call a deployment that failed. ``took_over``: its version was live already."""
    if took_over:
        return "Didn't answer after it went live"
    step = next((s for s in steps or [] if s["state"] == "failed"), {})
    if why := _WHY.get(step.get("why", "")):
        return why
    return "Rollback failed" if kind == KIND_ROLLBACK else _FAILED.get(step.get("name", ""), "Deployment failed")


def _is_built(steps: Sequence[dict] | None) -> bool:
    return any(s["name"] == "build" and s["state"] not in ("waiting", "running") for s in steps or [])


async def read_histories(session: AsyncSession, team: str, stacks: Sequence[str]) -> dict[str, History]:
    """A cancelled deployment doesn't hide the failure before it."""
    if not stacks:
        return {}
    went = func.coalesce(Deployment.live_at, Deployment.updated_at)

    def first_of(order, *which):
        return (
            select(
                Deployment.id,
                func.row_number().over(partition_by=Deployment.project, order_by=order.desc()).label("place"),
            )
            .where(
                Deployment.tenant_id == team, Deployment.project.in_(stacks),
                Deployment.removed_at.is_(None), *which,
            )
            .subquery()
        )

    def rows_of(ranked):
        return (
            select(
                Deployment.id, Deployment.project, Deployment.status, Deployment.steps, Deployment.kind,
                Deployment.builder,
                Deployment.created_at, Deployment.live_at, went.label("went"),
            )
            .join(ranked, ranked.c.id == Deployment.id)
            .where(ranked.c.place == 1)
        )

    newest = {
        row.project: row
        for row in await session.execute(
            rows_of(first_of(Deployment.created_at, Deployment.status != STATUS_CANCELLED))
        )
    }
    live = {row.project: row for row in await session.execute(rows_of(first_of(went, went_live())))}
    coming = {
        row.project: Coming(
            row.id, row.kind != KIND_ROLLBACK and row.builder != BUILDER_TEMPLATE and not _is_built(row.steps)
        )
        for row in await session.execute(
            rows_of(first_of(Deployment.created_at, Deployment.status.in_((STATUS_QUEUED, STATUS_BUILDING))))
        )
    }
    found = {}
    for stack in {*newest, *live, *coming}:
        last, now = newest.get(stack), live.get(stack)
        failed = None
        if last is not None and last.status == STATUS_ERROR:
            took_over = last.live_at is not None
            failed = Failed(
                last.id, words_for(last.steps, last.kind, took_over=took_over), aware(last.created_at), took_over
            )
        found[stack] = History(
            coming=coming.get(stack), failed=failed,
            live_since=aware(now.went) if now else None, live_from=aware(now.created_at) if now else None,
        )
    return found
