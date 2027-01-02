"""What the console is told about projects. The same shapes as ``apps/console/src/contract/projects.ts``."""

import re
from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from app.models import Deployment
from app.models.deployment import BUILDER_TEMPLATE, STATUS_ERROR, STATUS_READY
from app.modules.console.state import how_parts_are
from app.modules.deploys.steps import StepName
from app.services.app_logs import Level
from app.services.app_origin import Origin
from app.services.build_diagnostics import analyze_build_log
from app.services.docker_engine import StackPart
from app.services.reach import ProjectAccessName
from app.times import aware


class Out(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class StepOut(Out):
    name: StepName
    state: Literal["done", "running", "failed", "waiting"]
    seconds: float | None
    # The line of the log it began at, counted from 0. None when it never began, or from before this was kept.
    line: int | None = None


class FailureOut(Out):
    title: str
    advice: str


class DeploymentOut(Out):
    id: str
    app: str
    kind: Literal["deployment", "rollback", "made_live"]
    status: Literal["queued", "building", "ready", "error", "cancelled"]
    message: str | None
    author: str | None
    branch: str
    commit: str
    created_at: datetime
    live_at: datetime | None
    seconds: float | None
    steps: list[StepOut]
    # Only when one deployment is asked for, as is ``failure``.
    log: str
    failure: FailureOut | None
    can_roll_back: bool


class EnvironmentOut(Out):
    # What a new service is placed by.
    id: str
    slug: str
    name: str
    kind: Literal["production", "staging", "preview"]


Busy = Literal["restoring", "starting", "deploying"]


class ServiceProblemOut(Out):
    """What is wrong with a service. ``at`` and ``deployment`` say which deployment failed, and
    ``still`` when the version was deployed that runs all the same."""

    model_config = ConfigDict(from_attributes=True)

    what: str
    at: datetime | None = None
    deployment: str = ""
    still: datetime | None = None


class ProjectProblemOut(ServiceProblemOut):
    """``ref`` finds the service's own page. ``main``: it is the app that visitors see."""

    service: str
    kind: Literal["app", "database"]
    ref: str
    main: bool


class ComingOut(Out):
    """A deployment that waits or works. Meanwhile the app can't be started, stopped or restarted."""

    model_config = ConfigDict(from_attributes=True)

    deployment: str
    can_cancel: bool


class ServiceOut(Out):
    id: str
    kind: Literal["app", "database"]
    name: str
    # What its own page is found by: the database's id, or the app's stack name.
    ref: str
    detail: str
    state: Literal["running", "stopped", "unknown"]
    # Where people open an app that has run. Null for databases.
    address: str | None
    origin: Origin | None
    # False for an app whose first deployment failed. It goes along when the project is deleted.
    ever_ran: bool
    # A new version of the app is on its way, and since when the one before it is live.
    deploying: bool = False
    coming: ComingOut | None = None
    # Nothing of it runs: Docker starts it again and again, because it keeps stopping.
    crashing: bool = False
    live_since: datetime | None = None
    busy: Busy | None = None
    # The first is how it is now, a failed deployment comes after that.
    problems: list[ServiceProblemOut] = []


class ProjectSummaryOut(Out):
    slug: str
    name: str
    address: str | None
    # Unknown when the server can't be asked.
    state: Literal["live", "stopped", "unknown", "empty"]
    deployments: list[DeploymentOut]
    main_app: str | None = None
    # What the main app is busy with, and the problems of all services in production.
    busy: Busy | None = None
    problems: list[ProjectProblemOut] = []
    # Of one whose mail they only look after, just the name is told.
    access: ProjectAccessName = "all"


class KeptDataOut(Out):
    """A removed app whose data is still on the server. ``name`` stays taken until it is deleted."""

    id: str
    name: str
    removed_at: datetime


class ProjectDetailOut(Out):
    slug: str
    name: str
    environments: list[EnvironmentOut]
    environment: EnvironmentOut
    address: str | None
    services: list[ServiceOut]
    main_app: str | None
    live: DeploymentOut | None
    # Of the open environment.
    kept_data: list[KeptDataOut]
    access: ProjectAccessName = "all"


class PartOut(Out):
    """One of the containers an app is made of."""

    name: str
    image: str
    # Failed: it stopped with an error while the rest goes on. Paused: a backup reads its files.
    state: Literal["running", "crashing", "paused", "failed", "finished", "stopped", "unknown"]


class AppDetailOut(Out):
    """``parts_note`` says why there are no parts, when that isn't because the app never ran.
    ``waiting``: whether its variables were changed since it was deployed."""

    service: ServiceOut
    live: DeploymentOut | None
    parts: list[PartOut]
    parts_note: str = ""
    waiting: bool | None


class AppAddedOut(Out):
    slug: str
    app: str
    deployment_id: str


class LogLineOut(Out):
    model_config = ConfigDict(from_attributes=True)

    # None for a line that Docker added itself.
    time: datetime | None
    # Empty when the app has only one.
    container: str
    level: Level
    text: str
    # Part of the error or warning above it, such as a line of a stack trace.
    follows: bool


class LogsOut(Out):
    """Oldest first. ``more`` says that older lines are left out."""

    lines: list[LogLineOut]
    more: bool


class LogsCardOut(Out):
    """``errors`` counts those in the newest ``checked`` lines. ``note`` says why there are no lines."""

    app: str | None
    note: str = ""
    lines: list[LogLineOut] = []
    errors: int = 0
    checked: int = 0


class VariableOut(Out):
    key: str
    # None for a secret: its value never leaves the server.
    value: str | None
    secret: bool


class ReferenceOut(Out):
    service: str
    fields: list[str]


class VariablesOut(Out):
    variables: list[VariableOut]
    # A preview uses the variables of its app.
    read_only: bool
    references: list[ReferenceOut]
    # Whether the app runs with others than these. None: nobody knows.
    waiting: bool | None
    # The commit to deploy to apply them without newer code. Empty when there is none.
    applies: str
    # Those to enter again: they can't be read or filled in, and a deployment would fail.
    unreadable: list[str]


def live_since(d: Deployment) -> datetime | None:
    if d.status != STATUS_READY and d.live_at is None:
        return None
    # Deployments from before this was kept: they went live when they ended.
    return aware(d.live_at or d.updated_at)


def live_version(rows: Sequence[Deployment]) -> Deployment | None:
    """What visitors of one app see now, whichever deployment was started last."""
    return max((d for d in rows if live_since(d)), key=live_since, default=None)


def kept_images(rows: Sequence[Deployment], keep: int | None) -> set[str]:
    """The images that a rollback can start. Counted as ``drop_old_images`` does:
    different images, newest first. Without ``keep`` nothing is ever cleaned up."""
    ready = sorted((d for d in rows if d.status == STATUS_READY and d.image), key=lambda d: aware(d.created_at))
    return set(list(dict.fromkeys(d.image for d in reversed(ready)))[:keep])


def view_parts(containers: Sequence[dict], *, runs: bool, pausing: bool = False) -> list[PartOut]:
    """By name. When nothing of the app runs, how each part took being stopped says nothing.
    ``pausing``: a backup reads its files right now, so what is paused goes on by itself."""
    parts: list[StackPart] = []
    images: dict[str, str] = {}
    for container in containers:
        name, code = str(container.get("Service") or ""), container.get("ExitCode")
        if not name:
            continue
        said = str(container.get("State") or "")
        if pausing and said == "paused":
            said = "running"
        parts.append(StackPart("", name, said, code if isinstance(code, int) else None))
        if name not in images or said == "running":
            # A name and password may be in front of the registry. Nobody needs to see those.
            images[name] = re.sub(r"^[^/]*@(?=[^/]+/)", "", str(container.get("Image") or ""))
    return [
        PartOut(name=name, image=images[name], state="stopped" if how == "failed" and not runs else how)
        for name, how in how_parts_are(parts).items()
    ]


FROM_MARKETPLACE = "Installed from the marketplace"
_TRY_AGAIN = "Try again, or look at the log."


# Of an app from the marketplace, by the step that failed.
_INSTALL_FAILED = {
    "prepare": ("", _TRY_AGAIN),
    "download": ("The app couldn't be downloaded.", "The end of the log says why. Often it works a few minutes later."),
    "start": ("Docker couldn't start the app.", "The end of the log says why."),
    "check": ("", "What it wrote last is at the end of the log."),
}


def failure_of(d: Deployment) -> FailureOut | None:
    if d.status != STATUS_ERROR:
        return None
    step = next((s for s in d.steps or [] if s["state"] == "failed"), {})
    if step.get("why") == "restart":
        # It has nothing to do with what the step is about.
        return FailureOut(title=d.error, advice=_TRY_AGAIN)
    failed = step.get("name")
    if failed in _INSTALL_FAILED:
        title, advice = _INSTALL_FAILED[failed]
        return FailureOut(title=title or d.error, advice=advice)
    if failed == "health":
        return FailureOut(
            title=d.error, advice="Check that the app starts, and that it listens on the port it is given."
        )
    known = analyze_build_log(d.log, status=d.status, error=d.error)
    # Deployments from before there were steps have none. Of the others the log is read when the build failed.
    if failed == "build" or not d.steps or (failed == "code" and known.category == "source"):
        if known.category != "unknown":
            return FailureOut(title=known.likely_causes[0], advice=known.suggested_fixes[0])
        if failed == "build":
            return FailureOut(title="The build stopped with an error.", advice="The end of the log says why.")
    return FailureOut(title=d.error or "The deployment stopped.", advice=_TRY_AGAIN)


def view_deployment(d: Deployment, *, can_roll_back: bool, whole: bool = False) -> DeploymentOut:
    """``whole`` adds the log and what went wrong, which are read for one deployment at a time."""
    steps = [StepOut(**step) for step in d.steps or []]
    ended = d.status in (STATUS_READY, STATUS_ERROR)
    return DeploymentOut(
        id=d.id,
        app=d.project,
        kind=d.kind,
        status=d.status,
        message=d.commit_message or (FROM_MARKETPLACE if d.builder == BUILDER_TEMPLATE else None),
        author=d.started_by or d.commit_author or None,
        branch=d.ref if d.git_url else "",
        commit=d.commit,
        created_at=aware(d.created_at),
        live_at=live_since(d),
        seconds=sum(s.seconds or 0 for s in steps) if steps and ended else None,
        steps=steps,
        log=d.log if whole else "",
        failure=failure_of(d) if whole else None,
        can_roll_back=can_roll_back,
    )


class MountOut(Out):
    service: str
    type: str
    name: str
    destination: str
    read_only: bool


class KeptFolderOut(Out):
    """What the next deployment gets. ``None`` is unknown: Docker didn't answer."""

    name: str
    path: str
    attached: bool
    in_use: bool | None
    holds_files: bool | None


class VolumesOut(Out):
    """Where an app keeps data that outlives a restart. Host paths are never shown."""

    app: str | None
    # Its name in `/api/v1/apps/{project}/volumes`, where an app from Git changes its volumes.
    project: str | None = None
    note: str
    can_change: bool = False
    from_git: bool = False
    preview: bool = False
    mounts: list[MountOut]
    volumes: list[KeptFolderOut] = []


class ProblemOut(Out):
    service: str
    what: str
    deployment: str


class ServiceDataOut(Out):
    service: str
    names: list[str]


class ArrowOut(Out):
    """``source`` uses ``target``. Only the names of its variables, never what they hold."""

    source: str
    target: str
    variables: list[str]


class PlaceOut(Out):
    card: str
    x: int
    y: int


class MapOut(Out):
    """What a project's map shows beside its services. ``data_note`` says why there is no data."""

    problems: list[ProblemOut]
    data: list[ServiceDataOut]
    data_note: str
    arrows: list[ArrowOut]
    places: list[PlaceOut]


class EventOut(Out):
    id: str
    actor: str
    action: str
    target: str
    details: str
    at: datetime
    # The AI app that did it for them. Empty when they did it themselves.
    through: str = ""


class ActivityOut(Out):
    events: list[EventOut]
    more: bool


class TeamOut(Out):
    name: str
    slug: str
