"""Deploys — build a git repo into an image and run it as a Tetra app (the Vercel loop).

Builds run **asynchronously**: the request creates a queued Deployment row and returns its id
immediately, while a background task clones+builds (Dockerfile precedence, else Nixpacks), runs the
image through the Tetra Engine with edge routing, and records it in the shared tenant app inventory.
The Deployment row carries the live status + a step log the console polls. Gated by
ENABLE_PROVIDER_ACTIONS.
"""

import asyncio
import hashlib
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from secrets import token_hex
from typing import TYPE_CHECKING

import yaml
from fastapi import Request
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.config import get_settings
from app.db import session_scope
from app.models import AppEnvVar, DeployHook, PreviewEnv, Tenant, TenantResource, WorkspaceApp
from app.models.deployment import (
    KIND_DEPLOYMENT,
    KIND_MADE_LIVE,
    KIND_ROLLBACK,
    STATUS_BUILDING,
    STATUS_CANCELLED,
    STATUS_ERROR,
    STATUS_QUEUED,
    STATUS_READY,
    Deployment,
    utc_now,
)
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.models.workspace import KIND_APP
from app.modules.deploys.app_settings import AppConfig, AppSettingsService, without_password
from app.modules.deploys.steps import ROLLBACK_STEPS, StepLog
from app.modules.workspaces.service import WorkspaceService
from app.services import kept_data
from app.services.app_origin import refuse_other_origins
from app.services.app_turns import one_at_a_time
from app.services.app_volumes import AppVolumes, Volume
from app.services.builder import Builder, BuildError, Source, is_git_address
from app.services.deploy_keys import DeployKeys, KeyProblem
from app.services.deployment_history import drop_other_hooks, forget_app
from app.services.docker_engine import DockerEngine, DockerEngineError, sanitize_project_name
from app.services.edge import app_hostname, apply_edge, edge_enabled
from app.services.edge_status import edge_status
from app.services.health import HealthCheck, HealthCheckFailed, HealthCheckStopped
from app.services.limits import apply_resource_limits
from app.services.notifications import DEPLOY_FAILED, DEPLOY_SUCCEEDED, NotificationService
from app.services.placement import ensure_stack_name_free, placement_environment
from app.services.quota import QuotaService
from app.services.registry import ImageRegistry, is_registry_qualified
from app.services.secrets import decrypt, encrypt
from app.services.stack_names import LONGEST_NAME
from app.services.tenant_network import apply_tenant_network, tenant_network_name
from app.services.volume_filling import VolumeFilling, room_for_volumes

if TYPE_CHECKING:
    from app.services.build_diagnostics import BuildDiagnoser


logger = logging.getLogger(__name__)

_VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Nixpacks runs on the server, would read the file this names and show it in its errors.
_NOT_FOR_BUILDS = {"NIXPACKS_CONFIG_FILE"}

_TERMINAL_STATES = {STATUS_READY, STATUS_ERROR, STATUS_CANCELLED}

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


WENT_BACK = (
    "The new version didn't answer after it took over, so the last working version is back. "
    "The files stay as the new version left them."
)
STAYS_UP = (
    "The new version didn't answer after it took over. There is no earlier version to go back to, "
    "so it stays up."
)


class AppRemoved(Exception):
    """The app was removed while it was being deployed."""


class StaysUp(DockerEngineError):
    """The deployment failed, but its version is what runs now."""


def _failed(exc: Exception) -> dict[str, object]:
    """What to save about a deployment that ended with this."""
    live = {"live_at": utc_now()} if isinstance(exc, StaysUp) else {}
    return {"status": STATUS_ERROR, "error": str(exc)[:500], **live}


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
                if row and row.status not in _TERMINAL_STATES:
                    _mark_cancelled(row, "the app was removed")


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


def health_copy_name(project: str, deployment_id: str) -> str:
    """The stack that a new version is tried in. Known by the deployment, so that one left behind
    by a restart of the panel can be found."""
    return f"{project}_next-{deployment_id[:8]}"


def _ends_with_app(deployment_id: str) -> Callable[[], None]:
    """Raises once the app of this deployment is being removed."""
    def check() -> None:
        if deployment_id in _removed:
            raise AppRemoved

    return check


def _spawn_background(coro, *, deployment_id: str | None = None, cancellable: bool = False) -> None:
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

async def was_live(session: AsyncSession, tenant_id: str | None, project: str) -> bool:
    """Also with a version that failed only after it took over, and stayed."""
    return await session.scalar(
        select(Deployment.id)
        .where(
            Deployment.tenant_id == (tenant_id or ""), Deployment.project == project,
            or_(Deployment.status == STATUS_READY, Deployment.live_at.is_not(None)),
            Deployment.removed_at.is_(None),
        )
        .limit(1)
    ) is not None


async def _place_stays(session: AsyncSession, tenant_id: str | None, project: str) -> bool:
    still_to_come = await session.scalar(
        select(Deployment.id)
        .where(
            Deployment.tenant_id == (tenant_id or ""), Deployment.project == project,
            Deployment.status.in_((STATUS_QUEUED, STATUS_BUILDING)), Deployment.removed_at.is_(None),
        )
        .limit(1)
    )
    return still_to_come is not None or await was_live(session, tenant_id, project)


async def give_place_back(session: AsyncSession, tenant_id: str | None, project: str) -> None:
    """A deployment has ended without going live. The last one of an app that never was live gives
    the app's place in the plan back, and with it its record and its name. While another one is
    still to come they stay: that one may go live."""
    quota = QuotaService(session, tenant_id or "")
    await quota.wait_turn()
    if await _place_stays(session, tenant_id, project):
        return
    # A preview has no place in the plan.
    if await DeploysService._preview(session, tenant_id, project) is None:
        await quota.release(project)


def _mark_cancelled(deployment: Deployment, reason: str) -> None:
    deployment.status = STATUS_CANCELLED
    deployment.error = "Cancelled by user."
    line = f"✗ cancelled — {reason}"
    deployment.log = f"{deployment.log}\n{line}" if deployment.log else line


# Sentinel so explain_deployment can distinguish "use the default AI diagnoser" from an
# explicit diagnoser=None (heuristic-only).
_UNSET = object()

# fetch() -> (status, log_text) for the deployment, or None if it is gone/inaccessible.
DeploymentFetch = Callable[[], Awaitable[tuple[str, str] | None]]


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
        if status_value in _TERMINAL_STATES:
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


def preview_project_name(project: str, branch: str) -> str:
    """Vercel-style preview stack name: ``blog`` + ``feat/login`` → ``blog-git-feat-login``.
    One too long for an address is cut, and a hash keeps two such branches apart."""
    name = sanitize_project_name(f"{project}-git-{branch}")
    if len(name) <= LONGEST_NAME:
        return name
    end = hashlib.sha256(f"{project}\0{branch}".encode()).hexdigest()[:8]
    return f"{name[:LONGEST_NAME - len(end) - 1].rstrip('-_')}-{end}"


def compose_for_image(
    image: str, port: int, env: dict[str, str] | None = None, volumes: Sequence[Volume] = (),
    fresh: dict[str, str] | None = None,
) -> str:
    """Minimal one-service compose wrapping a built image; edge labels applied separately.

    PORT is injected so Nixpacks-built apps (which listen on $PORT) bind the routed port.
    ``env`` (already-decrypted tenant vars) is layered on top; a user-supplied PORT is
    ignored so it can't override the router-assigned port. ``fresh`` has volumes without a name,
    by folder.
    """
    environment = [f"PORT={port}"]
    for key, value in (env or {}).items():
        if key == "PORT":
            continue
        # Compose would read $NAME as one of its own variables.
        environment.append(f"{key}={value}".replace("$", "$$"))
    app: dict[str, object] = {
        "image": image,
        "restart": "unless-stopped",
        "environment": environment,
        "expose": [str(port)],
    }
    compose: dict[str, object] = {"services": {"app": app}}
    mounts = [(v.name, v.path, {}) for v in volumes if v.attached]
    mounts += [
        (f"unnamed_{n}", folder, {"external": True, "name": name})
        for n, (folder, name) in enumerate((fresh or {}).items())
    ]
    if mounts:
        # The panel puts the image's files into the app's own. Docker would also give the folder
        # back to root, each time a container is made. The others are Docker's to fill.
        app["volumes"] = [
            {"type": "volume", "source": key, "target": folder}
            | ({} if about else {"volume": {"nocopy": True}})
            for key, folder, about in mounts
        ]
        compose["volumes"] = {key: about for key, _, about in mounts}
    return yaml.safe_dump(compose, sort_keys=False)


@dataclass(frozen=True, slots=True)
class Version:
    """An image, and everything it is started with."""

    project: str
    image: str
    port: int
    env: dict[str, str]
    volumes: list[Volume]
    # Those of a preview start empty.
    preview: bool
    own_hosts: list[str]
    network: str
    cpu: int
    mem: int

    def compose(self, *, public: bool, fresh: dict[str, str] | None = None) -> str:
        text = compose_for_image(self.image, self.port, self.env, self.volumes, fresh)
        if public:
            text = apply_edge(text, project=self.project, port=str(self.port))
        text = apply_resource_limits(text, cpu_millicores=self.cpu, mem_mb=self.mem)
        return apply_tenant_network(text, self.network)


class DeploysService:
    def __init__(self, request: Request) -> None:
        self.request = request
        settings = get_settings()
        self.engine = DockerEngine(docker_bin=settings.docker_bin)
        self.builder = Builder(
            docker_bin=settings.docker_bin,
            nixpacks_bin=settings.nixpacks_bin,
            github_token=settings.github_token,
        )
        self.health = HealthCheck(self.engine)
        self.registry = ImageRegistry(url=settings.registry_url, docker_bin=settings.docker_bin)
        self.keep_images = settings.registry_keep_images
        self.base_domain = settings.apps_base_domain
        self.actions_enabled = settings.enable_provider_actions

    def _require_actions(self) -> None:
        if not self.actions_enabled:
            raise DockerEngineError(
                message="Provider actions are disabled (ENABLE_PROVIDER_ACTIONS=false).", code=403
            )

    @staticmethod
    def _require_git_address(git_url: str) -> None:
        if not is_git_address(git_url) or len(git_url) > 500:
            raise DockerEngineError(
                message="Enter the address of the repository, such as https://github.com/acme/shop.",
                code=422,
            )

    async def start_deploy_for_tenant(
        self,
        tenant_id: str | None,
        *,
        git_url: str,
        ref: str,
        name: str,
        port: int,
        environment_id: str | None = None,
        started_by: str = "",
    ) -> str:
        """Create + commit a queued Deployment, kick off the background build, return its id.

        Atomically reserves a quota slot BEFORE the background task is scheduled.
        QuotaExceeded propagates to the caller (→ 402 handler); no task is created.
        With ``environment_id`` the new service is recorded in that environment (ADR 0019).
        """
        self._require_actions()
        self._require_git_address(git_url)
        project = sanitize_project_name(name)
        async with session_scope() as session:
            placement = await placement_environment(session, tenant_id, environment_id)
            await ensure_stack_name_free(session, tenant_id, project, verb="deployed")

            # Atomically check quota and reserve BEFORE the build is scheduled.
            # QuotaExceeded is not caught here — it rolls back and propagates.
            # Per-app allocation is plan-derived (larger tiers → larger cgroup
            # caps at build time via _limits_for), floored at the global defaults.
            quota = QuotaService(session, tenant_id or "")
            allocation = await quota.plan_allocation()
            await quota.check_and_reserve(project, allocation, name)
            await forget_app(session, tenant_id, project)
            await drop_other_hooks(session, tenant_id, project, git_url)

            deployment = Deployment(
                tenant_id=tenant_id or "", project=project, git_url=git_url, ref=ref,
                status=STATUS_QUEUED, port=port, started_by=started_by,
            )
            session.add(deployment)
            await session.flush()
            deployment_id = deployment.id
            if placement is not None:
                await WorkspaceService(session).place(
                    placement, project, kind=KIND_APP, name=project
                )
        logger.info(
            "deployment %s queued for project '%s' (tenant %s)", deployment_id, project, tenant_id
        )
        _spawn_background(
            self._run_deploy(
                deployment_id, tenant_id, git_url=git_url, ref=ref, project=project, port=port
            ),
            deployment_id=deployment_id, cancellable=True,
        )
        return deployment_id

    async def _set(self, deployment_id: str, log: list[str], *, status: str | None = None, **fields) -> None:
        if _leaving:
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

    async def _notify_deploy(
        self, tenant_id: str | None, project: str, deployment_id: str, event: str,
        payload: dict[str, object],
    ) -> None:
        """Fire outbound webhook notifications for a deploy outcome. Best-effort:
        opens its own session and swallows every error so a webhook can NEVER
        affect the deploy that triggered it."""
        if not tenant_id:
            return
        try:
            async with session_scope() as session:
                await NotificationService(session).dispatch(
                    tenant_id, event, {"project": project, "deployment_id": deployment_id, **payload}
                )
        except Exception:  # noqa: BLE001 — notifications must never break a deploy
            logger.warning("deploy notification dispatch failed for %s", deployment_id, exc_info=True)

    async def _run_deploy(
        self, deployment_id: str, tenant_id: str | None, *, git_url: str, ref: str, project: str,
        port: int, env_project: str | None = None, commit: str = "",
    ) -> None:
        """``env_project`` lets preview stacks inherit the PARENT app's env vars and settings
        while building/running under their own project name (stack, subdomain, limits)."""
        log: list[str] = []
        steps = StepLog(log=log)

        async def save(**fields) -> None:
            await self._set(deployment_id, log, steps=steps.view(), **fields)

        async def say(line: str) -> None:
            log.append(line)
            await save()

        try:
            # Builds share a folder, and the last push must win.
            async with one_at_a_time(project):
                steps.start("code")
                await save(status=STATUS_BUILDING)
                # Resolve variables (and their service references) first, so a broken
                # reference fails the deploy before a build is spent on it.
                env = await self.env_map_for_deploy(tenant_id, env_project or project)
                async with session_scope() as session:
                    settings = AppSettingsService(session)
                    config = await settings.get(tenant_id, env_project or project)
                    # A push only knows the port its hook was made with, so the app's own is first.
                    live_port = await settings.live_port(tenant_id, env_project or project)
                    # Whose app it is counts, not who started it: its team reads what is built.
                    owner = await session.get(Tenant, tenant_id) if tenant_id else None
                    platform = owner is not None and owner.is_platform_scope
                    # The team's own key for this repository, if it has one, and then nothing else.
                    access = await DeployKeys(session, self.builder).access(tenant_id or "", git_url)
                    volumes = await AppVolumes(session).all(tenant_id, env_project or project)
                if volumes and env_project is None:
                    await VolumeFilling(self.engine, free=lambda: 0).refuse_strangers(project, volumes)
                variables, left_out = await self.build_variables(tenant_id, env_project or project, env)
                if variables:
                    log.append(f"→ the build gets {', '.join(variables)} (can be read in the image)")
                if left_out:
                    log.append(
                        f"! the build doesn't get {', '.join(left_out)}: secret variables and database "
                        "details would stay readable in the image, and some names aren't allowed"
                    )
                await say(f"→ cloning {without_password(git_url)} @ {commit or ref}")

                async def on_source(source: Source) -> None:
                    steps.start("build")
                    await save(
                        commit=source.commit, commit_message=source.message,
                        commit_author=source.author,
                    )

                # Stream real build output into the log as it is produced, throttling DB
                # writes to ~1/sec so a chatty build doesn't hammer the row. Without this
                # the log froze between "cloning" and "built" for the whole build.
                last_flush = time.monotonic()

                async def _on_build_line(line: str) -> None:
                    nonlocal last_flush
                    log.append(line)
                    now = time.monotonic()
                    if now - last_flush >= 1.0:
                        last_flush = now
                        await save()

                build = await self.builder.build_from_git(
                    git_url, ref, project=project, commit=commit,
                    options=replace(config.build, variables=variables),
                    on_line=_on_build_line, on_source=on_source, panel_access=platform and access is None,
                    access=access,
                    wanted_ports=[p for p in (live_port, port) if p], build_id=deployment_id[:8],
                )
                # Point of no return: from here the new version is pushed and started, so a
                # cancel now could leave a half-started stack. Stop accepting cancels.
                _cancellable.discard(deployment_id)
                effective_port = build.port or port
                log.append(f"✓ built {build.image} via {build.builder}")

                # Push non-preview builds to the registry so rollback survives local
                # eviction; record the registry-qualified ref so compose can re-pull it.
                image_ref = build.image
                if env_project is None and self.registry.enabled:
                    pushed = await self.registry.push(build.image)
                    if pushed:
                        image_ref = pushed
                        log.append(f"✓ pushed to registry as {pushed}")
                    else:
                        log.append("⚠ registry push failed — image is local-only (rollback may not survive pruning)")

                # Persist the ref NOW (row still BUILDING): retention's in-flight guard and
                # failed-deploy cleanup both need to see which image this build owns.
                await save(
                    image=image_ref, builder=build.builder, commit=build.commit, port=effective_port
                )
                if env:
                    await say(f"→ injecting {len(env)} environment variable(s)")
                # Reservation made in start_deploy_for_tenant stays on success.
                domain = await self._go_live(
                    deployment_id, tenant_id, project=project, image=image_ref, port=effective_port,
                    env=env, config=config, steps=steps, say=say, settings_of=env_project or "",
                )
                log.append(f"✓ live at https://{domain}" if domain else "✓ running")
                await save(status=STATUS_READY, domain=domain, live_at=utc_now())
            logger.info(
                "deployment %s ready: project '%s' image %s", deployment_id, project, image_ref
            )
            # Only notify for real (non-preview) app deploys.
            if env_project is None:
                await self._notify_deploy(
                    tenant_id, project, deployment_id, DEPLOY_SUCCEEDED,
                    {"status": STATUS_READY, "domain": domain, "commit": build.commit},
                )
                await self._prune_old_images(tenant_id, project)
        except asyncio.CancelledError:
            logger.info("deployment %s cancelled (project '%s')", deployment_id, project)
            steps.fail()
            log.append("✗ cancelled — the running version was left as it was")
            await save(status=STATUS_CANCELLED, error="Cancelled by user.")
            await self._release_reservation(tenant_id, project)
            raise
        except AppRemoved:
            steps.fail()
            log.append("✗ the app was removed")
            await save(status=STATUS_CANCELLED, error="The app was removed.")
        except (BuildError, DockerEngineError, KeyProblem) as exc:
            logger.warning("deployment %s failed for project '%s': %s", deployment_id, project, exc)
            steps.fail()
            log.append(f"✗ {exc}")
            await save(**_failed(exc))
            await self._release_reservation(tenant_id, project)
            if env_project is None:
                await self._notify_deploy(
                    tenant_id, project, deployment_id, DEPLOY_FAILED,
                    {"status": STATUS_ERROR, "error": str(exc)[:500]},
                )
        except Exception as exc:  # never leave a deployment stuck in "building"
            logger.exception(
                "deployment %s crashed unexpectedly (project '%s')", deployment_id, project
            )
            steps.fail()
            log.append(f"✗ unexpected: {exc}")
            await save(status=STATUS_ERROR, error=str(exc)[:500])
            await self._release_reservation(tenant_id, project)
            if env_project is None:
                await self._notify_deploy(
                    tenant_id, project, deployment_id, DEPLOY_FAILED,
                    {"status": STATUS_ERROR, "error": str(exc)[:500]},
                )

    async def _go_live(
        self, deployment_id: str, tenant_id: str | None, *, project: str, image: str, port: int,
        env: dict[str, str], config: AppConfig, steps: StepLog, say: Callable[[str], Awaitable[None]],
        settings_of: str = "",
    ) -> str:
        """Check the new version beside the old one, then replace it. Returns the address."""
        version = await self._version(tenant_id, project, image, port, env, settings_of)
        if version.network:
            await say("→ joining the private network shared with this team's databases")
        if deployment_id in _removed:
            raise AppRemoved
        steps.start("health")
        await self._try_beside(deployment_id, version, config, say)
        steps.start("live")
        if warning := await self._prepare_edge():
            await say(warning)
        await say("→ sending visitors to the new version")
        address = await self._replace(deployment_id, tenant_id, version, config, say)
        if warning := await self._connect_domains(tenant_id, project):
            await say(warning)
        steps.finish()
        return address

    async def _try_beside(
        self, deployment_id: str, version: Version, config: AppConfig,
        say: Callable[[str], Awaitable[None]],
    ) -> None:
        """Its volumes are its own and empty, so that two versions never write into one file."""
        copy = health_copy_name(version.project, deployment_id)
        if version.volumes:
            try:
                filling = await self._filling()
                await filling.new_ones(
                    copy, version.image, version.volumes, say=say, check=_ends_with_app(deployment_id)
                )
            except BaseException:
                await self.health.remove(copy)
                raise
        try:
            await self.health.run(
                copy, version.compose(public=False), port=version.port, path=config.health_path,
                seconds=config.health_seconds, host=self._asked_as(version), say=say,
                given_up=lambda: deployment_id in _removed,
            )
        except HealthCheckStopped:
            raise AppRemoved from None

    def _asked_as(self, version: Version) -> str:
        """Many apps only answer to their own name."""
        return (version.own_hosts or [app_hostname(version.project) if self.base_domain else ""])[0]

    async def _filling(self) -> VolumeFilling:
        return VolumeFilling(self.engine, free=await room_for_volumes(self.engine))

    async def _prepare_edge(self) -> str:
        """The router's own network, which Docker may have lost. A router that is stopped is no
        reason not to deploy, but the log says so."""
        if not edge_enabled():
            return ""
        await self.engine.ensure_network(get_settings().edge_network)
        if (await edge_status(self.engine)).works is False:
            return "! visitors can't reach apps: the router isn't running on this server"
        return ""

    async def _connect_domains(self, tenant_id: str | None, project: str) -> str:
        """The route of the app's own domains, in case it couldn't be made when they were proven.
        The app is live either way. Returns what to say in the log when it fails."""
        from app.modules.domains.routes_stack import DomainRoutes

        try:
            if await self._custom_hosts(tenant_id, project):
                await DomainRoutes(self.engine).sync(tenant_id, project)
        except DockerEngineError as exc:
            logger.warning("own domains of '%s' not connected: %s", project, exc)
            return f"! the app's own domains aren't connected yet: {exc}"
        return ""

    async def _replace(
        self, deployment_id: str, tenant_id: str | None, version: Version, config: AppConfig,
        say: Callable[[str], Awaitable[None]],
    ) -> str:
        """Put this version in the place of the one that runs. An app that keeps files is checked
        again then: the copy that was tried didn't have them."""
        check = _ends_with_app(deployment_id)
        if not version.volumes:
            await self._start(deployment_id, version)
        elif version.preview:
            filling = await self._filling()
            await filling.new_ones(version.project, version.image, version.volumes, say=say, check=check)
            await self._start(deployment_id, version)
        else:
            try:
                async with self._with_files(tenant_id, version, say, check) as fresh:
                    await self._start(deployment_id, version, fresh)
                    if any(v.attached for v in version.volumes):
                        await say("→ checking the new version with the app's files")
                        await self.health.answers(
                            version.project, port=version.port, path=config.health_path,
                            seconds=config.health_seconds, host=self._asked_as(version), say=say,
                            given_up=lambda: deployment_id in _removed,
                        )
            except HealthCheckStopped:
                raise AppRemoved from None
            except HealthCheckFailed as exc:
                await say(f"✗ {exc}")
                await self._go_back(deployment_id, tenant_id, version, say, check)
        return f"{version.project}.{self.base_domain}" if self.base_domain else ""

    async def _start(
        self, deployment_id: str, version: Version, fresh: dict[str, str] | None = None
    ) -> None:
        check = _ends_with_app(deployment_id)
        check()
        await self.engine.deploy_public_stack(version.project, version.compose(public=True, fresh=fresh), {})
        check()

    @asynccontextmanager
    async def _with_files(
        self, tenant_id: str | None, version: Version, say: Callable[[str], Awaitable[None]],
        check: Callable[[], None],
    ) -> AsyncIterator[dict[str, str]]:
        async def mark_used(names: list[str]) -> None:
            async with session_scope() as session:
                await AppVolumes(session).mark_used(tenant_id, version.project, names)

        async def mark_copying(names: list[str], copying: bool) -> None:
            async with session_scope() as session:
                await AppVolumes(session).mark_copying(tenant_id, version.project, names, copying)

        filling = await self._filling()
        async with filling.ready(
            version.project, version.image, version.volumes, say=say, mark_used=mark_used,
            mark_copying=mark_copying, check=check,
        ) as fresh:
            yield fresh

    async def _go_back(
        self, deployment_id: str, tenant_id: str | None, version: Version,
        say: Callable[[str], Awaitable[None]], check: Callable[[], None],
    ) -> None:
        """Always raises: this deployment has failed, whatever runs in the end."""
        last = await self._last_working(tenant_id, version.project, but=deployment_id)
        check()
        if last is None:
            await self._connect_domains(tenant_id, version.project)
            raise StaysUp(message=STAYS_UP, code=502)
        await say(f"→ putting the last working version back ({last.commit[:7] or last.image})")
        older = replace(version, image=last.image, port=last.port)
        try:
            async with self._with_files(tenant_id, older, say, check) as fresh:
                await self._start(deployment_id, older, fresh)
        except DockerEngineError as exc:
            raise DockerEngineError(
                message="The new version didn't answer after it took over, and the last working "
                f"version couldn't be started: {exc}", code=502,
            ) from exc
        async with session_scope() as session:
            if (row := await session.get(Deployment, last.id)) is not None:
                row.live_at = utc_now()
        await self._connect_domains(tenant_id, version.project)
        raise DockerEngineError(message=WENT_BACK, code=502)

    async def _last_working(
        self, tenant_id: str | None, project: str, *, but: str
    ) -> Deployment | None:
        """The one that was live last, if its image is still to be had."""
        async with session_scope() as session:
            rows = [
                d for d in await self._history(session, tenant_id, project)
                if d.status == STATUS_READY and d.image and d.id != but
            ]
        gone: set[str] = set()
        for row in sorted(rows, key=lambda d: d.live_at or d.updated_at, reverse=True):
            if row.image in gone:
                continue
            if await self.registry.image_exists(row.image) or (
                is_registry_qualified(row.image) and await self.registry.pull(row.image)
            ):
                return row
            gone.add(row.image)
        return None

    async def _version(
        self, tenant_id: str | None, project: str, image: str, port: int, env: dict[str, str],
        settings_of: str = "",
    ) -> Version:
        """``settings_of`` is the app that a preview belongs to."""
        async with session_scope() as session:
            volumes = await AppVolumes(session).all(tenant_id, settings_of or project)
        cpu, mem = await self._limits_for(tenant_id, project)
        return Version(
            project=project, image=image, port=port, env=env, volumes=volumes,
            preview=bool(settings_of) and settings_of != project,
            own_hosts=await self._custom_hosts(tenant_id, project),
            network=await self._tenant_network(tenant_id), cpu=cpu, mem=mem,
        )

    def go_on(self, deployment_id: str) -> None:
        """Finish a deployment that the panel stopped in while it replaced the old version."""
        _spawn_background(self._go_on(deployment_id), deployment_id=deployment_id)

    async def _go_on(self, deployment_id: str) -> None:
        async with session_scope() as session:
            row = await session.get(Deployment, deployment_id)
            assert row is not None
            tenant_id, project, image, port = row.tenant_id, row.project, row.image, row.port
            log, steps = [*row.log.split("\n"), "→ the panel restarted here, going on"], StepLog.saved(row.steps)
            preview = await self._preview(session, tenant_id, project)
            env_project = preview.project if preview else project
            config = await AppSettingsService(session).get(tenant_id, env_project)

        async def say(line: str) -> None:
            log.append(line)
            await self._set(deployment_id, log, steps=steps.view())

        try:
            async with one_at_a_time(project), self._awake_after_all(tenant_id, project):
                env = await self.env_map_for_deploy(tenant_id, env_project)
                version = await self._version(tenant_id, project, image, port, env, env_project)
                if warning := await self._prepare_edge():
                    log.append(warning)
                domain = await self._replace(deployment_id, tenant_id, version, config, say)
                if warning := await self._connect_domains(tenant_id, project):
                    log.append(warning)
                steps.finish()
                log.append(f"✓ live at https://{domain}" if domain else "✓ running")
                await self._set(
                    deployment_id, log, steps=steps.view(), status=STATUS_READY, domain=domain,
                    live_at=utc_now(),
                )
        except Exception as exc:  # never leave a deployment stuck in "building"
            logger.warning("deployment %s could not go on after a restart: %s", deployment_id, exc)
            steps.fail()
            removed = isinstance(exc, AppRemoved)
            error = "The app was removed." if removed else str(exc)[:500]
            log.append(f"✗ {error}")
            ended = {"status": STATUS_CANCELLED, "error": error} if removed else _failed(exc)
            await self._set(deployment_id, log, steps=steps.view(), **ended)
            await self._release_reservation(tenant_id, project)

    @asynccontextmanager
    async def _awake_after_all(self, tenant_id: str | None, project: str) -> AsyncIterator[None]:
        """The panel may have stopped while it had the app stopped, to copy its files. When the
        deployment fails now, the app must run all the same."""
        try:
            yield
        except AppRemoved:
            raise
        except Exception:
            async with session_scope() as session:
                keeps_files = await AppVolumes(session).all(tenant_id, project)
            try:
                app = await self.engine.newest_container(project) if keeps_files else None
                if app and app.state == "exited":
                    await self.engine.start_stack(project)
            except DockerEngineError as exc:
                logger.warning("'%s' couldn't be started again: %s", project, exc)
            raise

    async def _release_reservation(self, tenant_id: str | None, project: str) -> None:
        if _leaving:
            return
        left = await self._volumes_left(tenant_id, project)
        # _run_deploy runs after the request session is closed, so open a fresh scope.
        async with session_scope() as session:
            if left and not await _place_stays(session, tenant_id, project):
                environment = await session.scalar(
                    select(WorkspaceApp.environment_id).where(
                        WorkspaceApp.tenant_id == (tenant_id or ""), WorkspaceApp.external_id == project
                    )
                )
                await kept_data.keep(session, tenant_id, project, environment or "", left)
            await give_place_back(session, tenant_id, project)

    async def _volumes_left(self, tenant_id: str | None, project: str) -> list[str]:
        """Before the name of an app that never was live is given back: its volumes, or another
        team's app would get them with the name. Those that no version has had are deleted."""
        async def volumes_to_go() -> list[Volume]:
            async with session_scope() as session:
                if await _place_stays(session, tenant_id, project):
                    return []
                return await AppVolumes(session).all(tenant_id, project)

        if not await volumes_to_go():
            return []
        async with one_at_a_time(project):
            # Another deployment may have come and gone.
            return await self._let_volumes_go(project, await volumes_to_go())

    async def _let_volumes_go(self, project: str, volumes: list[Volume]) -> list[str]:
        names = [v.docker_name(project) for v in volumes]
        try:
            owners = await self.engine.owners_of(names)
            mine = [name for name in names if owners.get(name) == project]
            unused = {v.docker_name(project) for v in volumes if not v.used}
            await self.engine.remove_volumes([name for name in mine if name in unused])
            return await self.engine.existing_volumes(mine) if mine else []
        except DockerEngineError as exc:
            logger.warning("couldn't see which volumes of '%s' are left: %s", project, exc)
            return names

    async def cancel_for_tenant(
        self, tenant_id: str | None, deployment_id: str, *, wait_seconds: float = 10.0
    ) -> str:
        """Cancel a queued or building deploy and return its status afterwards.

        A deploy can be cancelled while it clones and builds; the build commands are killed
        and the app keeps running its current version. Once the image is built, cancelling
        is refused (409). A deploy marked ``queued``/``building`` with no task in this
        process was orphaned by a panel restart and is simply marked cancelled.
        """
        self._require_actions()
        async with session_scope() as session:
            deployment = await session.get(Deployment, deployment_id)
            if deployment is None or deployment.tenant_id != (tenant_id or ""):
                raise DockerEngineError(message="Deployment not found.", code=404)
            if deployment.status in _TERMINAL_STATES:
                raise DockerEngineError(
                    message=f"Deployment already finished ({deployment.status}).", code=409
                )
            task = _deploy_tasks.get(deployment_id)
            if task is None:
                logger.info("marking orphaned deployment %s cancelled", deployment_id)
                _mark_cancelled(
                    deployment, "no build was running (the panel restarted mid-deploy)"
                )
                await give_place_back(session, tenant_id, deployment.project)
                return STATUS_CANCELLED
        if deployment_id not in _cancellable:
            raise DockerEngineError(
                message="The build has finished and the new version is starting; "
                "it can no longer be cancelled.",
                code=409,
            )
        logger.info("cancelling deployment %s", deployment_id)
        task.cancel()
        await asyncio.wait({task}, timeout=wait_seconds)
        async with session_scope() as session:
            deployment = await session.get(Deployment, deployment_id)
            if deployment is None:
                return STATUS_CANCELLED
            if task.done() and deployment.status not in _TERMINAL_STATES:
                # Cancelled before its first step ran, so _run_deploy never saw it.
                _mark_cancelled(deployment, "before the build started")
                await give_place_back(session, tenant_id, deployment.project)
            return deployment.status

    async def _prune_old_images(self, tenant_id: str | None, project: str) -> None:
        """Retention: keep the newest ``keep_images`` DISTINCT images of ``project``'s
        ready deployments (that's the rollback window — distinct, because rollbacks
        create duplicate rows re-pointing at old images and must not shrink the
        window); delete older ones locally and in the registry. Failed deployments'
        pushed images are cleaned up too. Best-effort and self-contained — it must
        NEVER fail a live deploy, so every failure path is swallowed. Only runs when a
        registry is configured: without one, local images are the only rollback copies
        and are left alone. Registry blob space is reclaimed by the offline
        ``garbage-collect --delete-untagged`` job (scripts/install-registry.sh).
        """
        keep = self.keep_images
        if keep <= 0 or not self.registry.enabled:
            return
        try:
            async with session_scope() as session:
                # If ANY deployment of this project is in flight (a rollback mid-pull,
                # a rebuild that hasn't recorded its ref yet), skip this cycle rather
                # than race it — prune re-runs after the next successful deploy.
                in_flight = await session.scalar(
                    select(Deployment.id)
                    .where(
                        Deployment.tenant_id == (tenant_id or ""),
                        Deployment.project == project,
                        Deployment.status.in_((STATUS_QUEUED, STATUS_BUILDING)),
                    )
                    .limit(1)
                )
                if in_flight is not None:
                    return
                images = list(
                    await session.scalars(
                        select(Deployment.image)
                        .where(
                            Deployment.tenant_id == (tenant_id or ""),
                            Deployment.project == project,
                            Deployment.status == STATUS_READY,
                            Deployment.image != "",
                        )
                        .order_by(Deployment.created_at.desc())
                    )
                )
                # Window over DISTINCT images by most-recent reference: a rollback
                # legitimately re-enters its target into the window without crowding
                # the count below N.
                ordered = list(dict.fromkeys(images))
                keep_set = set(ordered[:keep])
                # Images pushed for deployments that later FAILED are dead weight
                # unless a ready row still references them.
                error_images = list(
                    await session.scalars(
                        select(Deployment.image).where(
                            Deployment.tenant_id == (tenant_id or ""),
                            Deployment.project == project,
                            Deployment.status == STATUS_ERROR,
                            Deployment.image != "",
                        )
                    )
                )
                stale = [
                    img
                    for img in dict.fromkeys(ordered[keep:] + error_images)
                    if img not in keep_set
                ]
                # Cross-tenant safety: image names are only per-tenant unique
                # (tetra-<project>:<sha>) — never delete one another tenant references.
                shared = set()
                if stale:
                    shared = set(
                        await session.scalars(
                            select(Deployment.image).where(
                                Deployment.image.in_(stale),
                                Deployment.tenant_id != (tenant_id or ""),
                            )
                        )
                    )
            deleted: list[str] = []
            for image in stale:
                if image in shared:
                    continue
                await self.registry.remove_local(image)
                if not await self.registry.delete_remote(image):
                    logger.warning("registry tag delete failed for %s (retention)", image)
                deleted.append(image)
            if deleted:
                # Clear pruned refs off ERROR rows so later cycles don't re-delete them.
                async with session_scope() as session:
                    error_rows = await session.scalars(
                        select(Deployment).where(
                            Deployment.tenant_id == (tenant_id or ""),
                            Deployment.project == project,
                            Deployment.status == STATUS_ERROR,
                            Deployment.image.in_(deleted),
                        )
                    )
                    for row in error_rows:
                        row.image = ""
        except Exception:  # noqa: BLE001 — retention is best-effort by contract
            logger.exception("image retention pass failed for project '%s'", project)
            return

    def stream_logs(
        self,
        tenant_id: str | None,
        deployment_id: str,
        request: Request,
        *,
        poll_interval: float = 1.0,
        max_seconds: float = 900.0,
    ) -> AsyncIterator[str]:
        """SSE build-log stream for a native deployment, scoped to ``tenant_id``.

        Each poll opens a fresh session (the request session is not safe to hold
        across the long-lived generator); returns None → the stream emits ``error``.
        """

        async def fetch() -> tuple[str, str] | None:
            async with session_scope() as session:
                deployment = await self.get_deployment_for_tenant(session, tenant_id, deployment_id)
                if deployment is None:
                    return None
                return deployment.status, deployment.log

        return stream_deploy_log_events(
            fetch, request, poll_interval=poll_interval, max_seconds=max_seconds
        )

    # ── Environment variables (tenant-scoped, encrypted at rest) ───────────
    async def set_env_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        project: str,
        *,
        key: str,
        value: str,
        is_secret: bool = False,
        is_build_time: bool = False,
    ) -> None:
        """Upsert an env var for (tenant, project, key); the value is encrypted at rest."""
        existing = await session.scalar(
            select(AppEnvVar).where(
                AppEnvVar.tenant_id == (tenant_id or ""),
                AppEnvVar.project == project,
                AppEnvVar.key == key,
            )
        )
        from app.modules.workspaces.references import ServiceReferenceError, ServiceReferences

        try:
            await ServiceReferences(session).check(tenant_id, project, value)
        except ServiceReferenceError as exc:
            raise DockerEngineError(message=exc.message, code=422) from exc
        ciphertext = encrypt(value)
        if existing is not None:
            existing.value = ciphertext
            existing.is_secret = is_secret
            existing.is_build_time = is_build_time
        else:
            session.add(
                AppEnvVar(
                    tenant_id=tenant_id or "", project=project, key=key,
                    value=ciphertext, is_secret=is_secret, is_build_time=is_build_time,
                )
            )

    async def list_env_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, project: str
    ) -> list[AppEnvVar]:
        rows = await session.scalars(
            select(AppEnvVar)
            .where(AppEnvVar.tenant_id == (tenant_id or ""), AppEnvVar.project == project)
            .order_by(AppEnvVar.key)
        )
        return list(rows.all())

    async def delete_env_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, project: str, key: str
    ) -> bool:
        existing = await session.scalar(
            select(AppEnvVar).where(
                AppEnvVar.tenant_id == (tenant_id or ""),
                AppEnvVar.project == project,
                AppEnvVar.key == key,
            )
        )
        if existing is None:
            return False
        await session.delete(existing)
        return True

    async def _limits_for(self, tenant_id: str | None, project: str) -> tuple[int, int]:
        """(cpu_millicores, mem_mb) hard caps from the app's reservation row, falling back
        to config defaults (own session — runs post-request in the background task)."""
        settings = get_settings()
        async with session_scope() as session:
            row = await session.scalar(
                select(TenantResource).where(
                    TenantResource.tenant_id == (tenant_id or ""),
                    TenantResource.provider == PROVIDER_DOCKER,
                    TenantResource.resource_type == RESOURCE_TYPE_APP,
                    TenantResource.external_id == project,
                )
            )
        cpu = (row.cpu_millicores if row and row.cpu_millicores else 0) or settings.default_app_cpu_millicores
        mem = (row.mem_mb if row and row.mem_mb else 0) or settings.default_app_mem_mb
        return cpu, mem

    async def _tenant_network(self, tenant_id: str | None) -> str:
        """The tenant's private network, once it has a managed database ("" otherwise).

        Apps join it so they reach their databases by name; tenants without databases
        deploy exactly as before.
        """
        from app.modules.databases.service import tenant_has_databases

        async with session_scope() as session:
            if not await tenant_has_databases(session, tenant_id):
                return ""
        network = tenant_network_name(tenant_id)
        await self.engine.ensure_network(network, labels={"tetra.tenant": tenant_id or "platform"})
        return network

    async def _custom_hosts(self, tenant_id: str | None, project: str) -> list[str]:
        """The app's proven own domains (own session — runs post-request)."""
        from app.modules.domains.verified import verified_hostnames

        async with session_scope() as session:
            return await verified_hostnames(session, tenant_id, project)

    async def env_map_for_deploy(self, tenant_id: str | None, project: str) -> dict[str, str]:
        """Decrypted {key: value} for injection at deploy time, with service references
        (``${{shop-db.url}}``) filled in from the referenced service's current details (own
        session — runs post-request). A reference that doesn't resolve fails the deploy."""
        from app.modules.workspaces.references import ServiceReferenceError, ServiceReferences

        async with session_scope() as session:
            rows = await session.scalars(
                select(AppEnvVar).where(
                    AppEnvVar.tenant_id == (tenant_id or ""), AppEnvVar.project == project
                )
            )
            env = {row.key: decrypt(row.value) for row in rows.all()}
            try:
                return await ServiceReferences(session).resolve(tenant_id, project, env)
            except ServiceReferenceError as exc:
                raise DockerEngineError(message=exc.message, code=422) from exc

    async def build_variables(
        self, tenant_id: str | None, project: str, env: dict[str, str]
    ) -> tuple[dict[str, str], list[str]]:
        """Those of ``env`` that are marked for the build, and the names of the marked ones that it
        doesn't get: what a build is given can be read in the image afterwards."""
        from app.modules.workspaces.references import find_references

        async with session_scope() as session:
            marked = [
                row for row in await self.list_env_for_tenant(session, tenant_id, project)
                if row.is_build_time and row.key in env
            ]
        left_out = [
            row.key for row in marked
            if row.is_secret or find_references(decrypt(row.value))
            or row.key in _NOT_FOR_BUILDS or not _VARIABLE_NAME.fullmatch(row.key)
        ]
        return {row.key: env[row.key] for row in marked if row.key not in left_out}, left_out

    async def redeploy_for_tenant(
        self, tenant_id: str | None, *, git_url: str, ref: str, project: str, port: int,
        commit: str = "", kind: str = KIND_DEPLOYMENT, started_by: str = "",
    ) -> str:
        """Rebuild + redeploy an EXISTING app (webhook/manual redeploy).

        Unlike ``start_deploy_for_tenant`` this does NOT reserve a quota slot (the app
        already holds one) and requires the app to exist — a redeploy of a project with
        no reservation would bypass quota, so a missing app raises 404.
        """
        self._require_actions()
        async with session_scope() as session:
            # A first deployment that fails right now would take the app's record along.
            await QuotaService(session, tenant_id or "").wait_turn()
            existing = await session.scalar(
                select(TenantResource).where(
                    TenantResource.tenant_id == (tenant_id or ""),
                    TenantResource.provider == PROVIDER_DOCKER,
                    TenantResource.resource_type == RESOURCE_TYPE_APP,
                    TenantResource.external_id == project,
                )
            )
            if existing is None:
                raise DockerEngineError(
                    message=f"App '{project}' is not deployed; deploy it first.", code=404
                )
            await refuse_other_origins(session, tenant_id, project, known=True)
            deployment = Deployment(
                tenant_id=tenant_id or "", project=project, git_url=git_url, ref=ref,
                status=STATUS_QUEUED, port=port, commit=commit, kind=kind, started_by=started_by,
            )
            session.add(deployment)
            await session.flush()
            deployment_id = deployment.id
        _spawn_background(
            self._run_deploy(
                deployment_id, tenant_id, git_url=git_url, ref=ref, project=project, port=port,
                commit=commit,
            ),
            deployment_id=deployment_id, cancellable=True,
        )
        return deployment_id

    async def deploy_again(
        self, tenant_id: str | None, project: str, *, commit: str = "", started_by: str = ""
    ) -> str:
        """Deploy an app that is already there, from its own Git settings. With ``commit`` one
        that was deployed before, else the newest of its branch. Also for an app whose first
        deployment failed, and for a preview."""
        self._require_actions()
        async with session_scope() as session:
            rows = await self._history(session, tenant_id, project)
            if not rows:
                raise DockerEngineError(message="App not found.", code=404)
            await refuse_other_origins(session, tenant_id, project, known=True)
            self._refuse_while_running(rows)
            earlier = next((d for d in rows if d.commit == commit), None) if commit else None
            if commit and earlier is None:
                raise DockerEngineError(message="Commit not found.", code=404)
            preview = await self._preview(session, tenant_id, project)
            settings = AppSettingsService(session)
            config = await settings.get(tenant_id, preview.project if preview else project)
            port = await settings.port(tenant_id, project)
            reserved = preview is not None or await session.scalar(
                select(TenantResource.id).where(
                    TenantResource.tenant_id == (tenant_id or ""),
                    TenantResource.provider == PROVIDER_DOCKER,
                    TenantResource.resource_type == RESOURCE_TYPE_APP,
                    TenantResource.external_id == project,
                )
            )
        if preview is not None:
            deployment_id, _ = await self.deploy_preview_for_tenant(
                tenant_id, git_url=config.repository, branch=preview.branch,
                project=preview.project, port=port, commit=commit, started_by=started_by,
            )
            return deployment_id
        ref = earlier.ref if earlier else config.branch
        if reserved:
            return await self.redeploy_for_tenant(
                tenant_id, git_url=config.repository, ref=ref, project=project, port=port,
                commit=commit, started_by=started_by,
            )
        return await self._first_deploy_again(
            tenant_id, project, git_url=config.repository, ref=ref, port=port, commit=commit,
            started_by=started_by,
        )

    async def make_live(self, tenant_id: str | None, preview_project: str, *, started_by: str = "") -> str:
        """Build the commit of a preview again for its app. Not the preview's image: settings and
        variables can differ."""
        self._require_actions()
        async with session_scope() as session:
            preview = await self._preview(session, tenant_id, preview_project)
            live = next(
                (
                    d for d in await self._history(session, tenant_id, preview_project)
                    if d.status == STATUS_READY and d.commit
                ),
                None,
            )
            if preview is None or live is None:
                raise DockerEngineError(message="Nothing to make live.", code=404)
            project, commit = preview.project, live.commit
            self._refuse_while_running(await self._history(session, tenant_id, project))
            settings = AppSettingsService(session)
            config = await settings.get(tenant_id, project)
            port = await settings.port(tenant_id, project)
        return await self.redeploy_for_tenant(
            tenant_id, git_url=config.repository, ref=preview.branch, project=project, port=port,
            commit=commit, kind=KIND_MADE_LIVE, started_by=started_by,
        )

    async def _first_deploy_again(
        self, tenant_id: str | None, project: str, *, git_url: str, ref: str, port: int,
        commit: str, started_by: str,
    ) -> str:
        """The first deployment failed and gave its place back, so take one again."""
        async with session_scope() as session:
            await ensure_stack_name_free(session, tenant_id, project, verb="deployed")
            quota = QuotaService(session, tenant_id or "")
            await quota.check_and_reserve(project, await quota.plan_allocation(), project)
            deployment = Deployment(
                tenant_id=tenant_id or "", project=project, git_url=git_url, ref=ref, commit=commit,
                status=STATUS_QUEUED, port=port, started_by=started_by,
            )
            session.add(deployment)
            await session.flush()
            deployment_id = deployment.id
        _spawn_background(
            self._run_deploy(
                deployment_id, tenant_id, git_url=git_url, ref=ref, project=project, port=port,
                commit=commit,
            ),
            deployment_id=deployment_id, cancellable=True,
        )
        return deployment_id

    @staticmethod
    async def _history(session: AsyncSession, tenant_id: str | None, project: str) -> list[Deployment]:
        """Newest first, without the logs."""
        return list(
            await session.scalars(
                select(Deployment)
                .options(defer(Deployment.log))
                .where(
                    Deployment.tenant_id == (tenant_id or ""), Deployment.project == project,
                    Deployment.removed_at.is_(None),
                )
                .order_by(Deployment.created_at.desc())
            )
        )

    @staticmethod
    async def _preview(session: AsyncSession, tenant_id: str | None, project: str) -> PreviewEnv | None:
        return await session.scalar(
            select(PreviewEnv).where(
                PreviewEnv.tenant_id == (tenant_id or ""), PreviewEnv.preview_project == project
            )
        )

    @staticmethod
    def _refuse_while_running(rows: list[Deployment]) -> None:
        if any(d.status not in _TERMINAL_STATES for d in rows):
            raise DockerEngineError(message="A deployment is already running.", code=409)

    async def rollback_for_tenant(
        self, tenant_id: str | None, deployment_id: str, *, started_by: str = ""
    ) -> str:
        """Instant rollback: redeploy a PRIOR successful deployment's image, no rebuild.

        Creates a new Deployment pinned to the old image and re-runs the stack with
        current env. Requires the target to be a ``ready`` deployment with a built image
        and the app to still exist (no quota re-reservation). Registry-qualified images
        (ADR 0014) are re-pulled if evicted locally; local-only images must still exist.
        """
        self._require_actions()
        async with session_scope() as session:
            target = await self.get_deployment_for_tenant(session, tenant_id, deployment_id)
            if target is None:
                raise DockerEngineError(message="Deployment not found.", code=404)
            await refuse_other_origins(session, tenant_id, target.project)
            if target.status != STATUS_READY or not target.image:
                raise DockerEngineError(
                    message="Can only roll back to a successful deployment with a built image.",
                    code=409,
                )
            existing = await session.scalar(
                select(TenantResource).where(
                    TenantResource.tenant_id == (tenant_id or ""),
                    TenantResource.provider == PROVIDER_DOCKER,
                    TenantResource.resource_type == RESOURCE_TYPE_APP,
                    TenantResource.external_id == target.project,
                )
            )
            if existing is None:
                raise DockerEngineError(
                    message=f"App '{target.project}' is not deployed; deploy it first.", code=404
                )
            new_deployment = Deployment(
                tenant_id=tenant_id or "", project=target.project, git_url=target.git_url,
                ref=target.ref, status=STATUS_QUEUED, port=target.port,
                image=target.image, commit=target.commit, builder=target.builder,
                kind=KIND_ROLLBACK, commit_message=target.commit_message,
                commit_author=target.commit_author, started_by=started_by,
            )
            session.add(new_deployment)
            await session.flush()
            new_id = new_deployment.id
            project, image, port = target.project, target.image, target.port
        logger.info("rollback %s queued for project '%s' -> image %s", new_id, project, image)
        _spawn_background(
            self._run_rollback(new_id, tenant_id, project=project, image=image, port=port),
            deployment_id=new_id, cancellable=True,
        )
        return new_id

    async def _run_rollback(
        self, deployment_id: str, tenant_id: str | None, *, project: str, image: str, port: int
    ) -> None:
        log: list[str] = []
        steps = StepLog(ROLLBACK_STEPS, log=log)

        async def save(**fields) -> None:
            await self._set(deployment_id, log, steps=steps.view(), **fields)

        async def say(line: str) -> None:
            log.append(line)
            await save()

        try:
            async with one_at_a_time(project):
                # Only while it waits: there is no build to cancel.
                _cancellable.discard(deployment_id)
                await self._roll_back(
                    deployment_id, tenant_id, project=project, image=image, port=port,
                    log=log, steps=steps, save=save, say=say,
                )
        except AppRemoved:
            steps.fail()
            log.append("✗ the app was removed")
            await save(status=STATUS_CANCELLED, error="The app was removed.")
        except (BuildError, DockerEngineError) as exc:
            steps.fail()
            log.append(f"✗ {exc}")
            await save(**_failed(exc))
        except Exception as exc:  # never leave a deployment stuck in "building"
            steps.fail()
            log.append(f"✗ unexpected: {exc}")
            await save(status=STATUS_ERROR, error=str(exc)[:500])

    async def _roll_back(
        self, deployment_id: str, tenant_id: str | None, *, project: str, image: str, port: int,
        log: list[str], steps: StepLog, save: Callable[..., Awaitable[None]],
        say: Callable[[str], Awaitable[None]],
    ) -> None:
        _ends_with_app(deployment_id)()
        log.append(f"→ rolling back to {image}")
        steps.start("health")
        await save(status=STATUS_BUILDING)
        if not await self.registry.image_exists(image):
            if is_registry_qualified(image):
                log.append("→ image not present locally — pulling from registry")
                await save()
                if not await self.registry.pull(image):
                    raise DockerEngineError(
                        message="Could not pull the rollback image from the registry — "
                        "it may be outside the retention window or the registry may be "
                        "unreachable; redeploy from git instead.",
                        code=409,
                    )
                log.append("✓ pulled")
            else:
                reason = (
                    "predates the registry"
                    if self.registry.enabled
                    else "no registry is configured to restore it"
                )
                raise DockerEngineError(
                    message="Rollback image was evicted from the host and "
                    f"{reason} — redeploy from git instead.",
                    code=409,
                )
        env = await self.env_map_for_deploy(tenant_id, project)
        async with session_scope() as session:
            config = await AppSettingsService(session).get(tenant_id, project)
        domain = await self._go_live(
            deployment_id, tenant_id, project=project, image=image, port=port, env=env,
            config=config, steps=steps, say=say,
        )
        log.append("✓ rolled back" + (f" — live at https://{domain}" if domain else ""))
        await save(status=STATUS_READY, image=image, port=port, domain=domain, live_at=utc_now())

    # ── Preview environments (per-branch ephemeral stacks) ─────────────────
    async def deploy_preview_for_tenant(
        self, tenant_id: str | None, *, git_url: str, branch: str, project: str, port: int,
        commit: str = "", started_by: str = "",
    ) -> tuple[str, str]:
        """Deploy (or refresh) the preview environment for ``branch`` of ``project``.

        Previews are separate Tetra Engine stacks named ``{project}-git-{branch}`` on
        their own subdomain, inheriting the parent app's env vars. They bypass app
        quota but are capped by ``max_previews_per_project`` and run with default
        resource limits. Returns ``(deployment_id, preview_domain)``.
        """
        self._require_actions()
        settings = get_settings()
        async with session_scope() as session:
            await refuse_other_origins(session, tenant_id, project)
            # The number of previews and the name are looked at below.
            await QuotaService(session, tenant_id or "").wait_turn()
            preview = await session.scalar(
                select(PreviewEnv).where(
                    PreviewEnv.tenant_id == (tenant_id or ""),
                    PreviewEnv.project == project,
                    PreviewEnv.branch == branch,
                )
            )
            # One that is there already keeps its name, also if it would get another one today.
            stack = preview.preview_project if preview else preview_project_name(project, branch)
            domain = f"{stack}.{self.base_domain}" if self.base_domain else ""
            if preview is None:
                count = await session.scalar(
                    select(func.count())
                    .select_from(PreviewEnv)
                    .where(
                        PreviewEnv.tenant_id == (tenant_id or ""),
                        PreviewEnv.project == project,
                    )
                )
                if (count or 0) >= settings.max_previews_per_project:
                    raise DockerEngineError(
                        message=(
                            f"Preview limit ({settings.max_previews_per_project}) reached for "
                            f"'{project}' — delete a preview or its branch first."
                        ),
                        code=409,
                    )
                # Removing a preview deletes its volumes, so it must never get somebody's name.
                await ensure_stack_name_free(session, tenant_id, stack, verb="deployed")
                preview = PreviewEnv(
                    tenant_id=tenant_id or "", project=project, branch=branch,
                    preview_project=stack, domain=domain,
                )
                session.add(preview)
            deployment = Deployment(
                tenant_id=tenant_id or "", project=stack, git_url=git_url, ref=branch,
                status=STATUS_QUEUED, port=port, commit=commit, started_by=started_by,
            )
            session.add(deployment)
            await session.flush()
            preview.last_deployment_id = deployment.id
            deployment_id = deployment.id
        _spawn_background(
            self._run_deploy(
                deployment_id, tenant_id, git_url=git_url, ref=branch, project=stack,
                port=port, env_project=project, commit=commit,
            ),
            deployment_id=deployment_id, cancellable=True,
        )
        return deployment_id, domain

    async def _remove_preview(self, preview_project: str) -> None:
        """Best-effort stack removal — the stack may already be gone."""
        try:
            await self.engine.remove_stack(preview_project, volumes=True)
        except DockerEngineError:
            pass

    async def remove_previews(self, session: AsyncSession, previews: list[PreviewEnv]) -> None:
        """Off the server and out of the project, and saved: who removes an app goes on with Docker,
        and nobody else could save meanwhile. An app that is removed takes all of its own along:
        without its push hook nothing else would ever stop them."""
        if not previews:
            return
        self._require_actions()
        # Before anything is written in this session: a deployment that is stopped writes too, and
        # SQLite lets only one do so.
        for preview in previews:
            await stop_deployments(preview.tenant_id, preview.preview_project)
            await self._remove_preview(preview.preview_project)
        for preview in previews:
            await forget_app(session, preview.tenant_id, preview.preview_project)
            await session.execute(
                delete(WorkspaceApp).where(
                    WorkspaceApp.tenant_id == preview.tenant_id,
                    WorkspaceApp.external_id == preview.preview_project,
                )
            )
            await session.delete(preview)
        await session.commit()

    async def teardown_preview_for_branch(
        self, tenant_id: str | None, project: str, branch: str
    ) -> bool:
        """Tear down the preview for ``branch`` (webhook branch-delete path)."""
        self._require_actions()
        async with session_scope() as session:
            preview = await session.scalar(
                select(PreviewEnv).where(
                    PreviewEnv.tenant_id == (tenant_id or ""),
                    PreviewEnv.project == project,
                    PreviewEnv.branch == branch,
                )
            )
            if preview is None:
                return False
            preview_id = preview.id
        return await self.delete_preview_for_tenant(tenant_id, preview_id)

    async def delete_preview_for_tenant(self, tenant_id: str | None, preview_id: str) -> bool:
        """Tear down a preview by id (console/CLI delete path), tenant-scoped."""
        self._require_actions()
        async with session_scope() as session:
            preview = await session.get(PreviewEnv, preview_id)
            if preview is None or preview.tenant_id != (tenant_id or ""):
                return False
            stack = preview.preview_project
        await stop_deployments(tenant_id, stack)
        async with session_scope() as session:
            preview = await session.get(PreviewEnv, preview_id)
            if preview is not None:
                await session.delete(preview)
            await forget_app(session, tenant_id, stack)
        await self._remove_preview(stack)
        return True

    async def list_previews_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, project: str | None = None
    ) -> list[PreviewEnv]:
        query = select(PreviewEnv).where(PreviewEnv.tenant_id == (tenant_id or ""))
        if project:
            query = query.where(PreviewEnv.project == project)
        rows = await session.scalars(query.order_by(PreviewEnv.created_at.desc()))
        return list(rows.all())

    # ── GitHub push-to-deploy hooks (secret encrypted at rest) ─────────────
    async def create_hook_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        project: str,
        *,
        git_url: str,
        ref: str = "main",
        port: int = 3000,
        previews: bool = True,
    ) -> tuple[DeployHook, str]:
        """Create a webhook for a project; returns (hook, raw_secret). The raw secret is
        shown to the owner once (to paste into GitHub) and stored only as ciphertext."""
        self._require_git_address(git_url)
        await refuse_other_origins(session, tenant_id, project)
        raw_secret = token_hex(20)
        hook = DeployHook(
            tenant_id=tenant_id or "", project=project, git_url=git_url, ref=ref, port=port,
            secret=encrypt(raw_secret), enabled=True, previews=previews,
        )
        session.add(hook)
        await session.flush()
        return hook, raw_secret

    async def list_hooks_for_tenant(
        self, session: AsyncSession, tenant_id: str | None
    ) -> list[DeployHook]:
        rows = await session.scalars(
            select(DeployHook)
            .where(DeployHook.tenant_id == (tenant_id or ""))
            .order_by(DeployHook.created_at.desc())
        )
        return list(rows.all())

    async def get_hook(self, session: AsyncSession, hook_id: str) -> DeployHook | None:
        """Load a hook by id — NOT tenant-scoped (the webhook receiver is unauthenticated
        and authenticates via HMAC, not a session)."""
        return await session.get(DeployHook, hook_id)

    async def delete_hook_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, hook_id: str
    ) -> bool:
        hook = await session.get(DeployHook, hook_id)
        if hook is None or hook.tenant_id != (tenant_id or ""):
            return False
        await session.delete(hook)
        return True

    async def get_deployment_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, deployment_id: str
    ) -> Deployment | None:
        deployment = await session.get(Deployment, deployment_id)
        if (
            deployment is not None
            and deployment.tenant_id == (tenant_id or "")
            and deployment.removed_at is None
        ):
            return deployment
        return None

    async def diagnose_deployment(
        self, deployment: Deployment, *, diagnoser: "BuildDiagnoser | None | object" = _UNSET
    ):
        """Diagnose an already-loaded deployment row (heuristic + optional AI enrichment).

        The offline heuristic always runs. AI enrichment is attempted only for *failed*
        deployments (a success has nothing to diagnose) and is best-effort — any error
        falls back to the heuristic, so this never raises on the AI path. Pass
        ``diagnoser=None`` to force heuristic-only.
        """
        from app.services.build_diagnostics import analyze_build_log, anthropic_diagnoser

        heuristic = analyze_build_log(
            deployment.log, status=deployment.status, error=deployment.error
        )
        fn = anthropic_diagnoser if diagnoser is _UNSET else diagnoser
        # AI only makes sense for real failures; the heuristic already answers non-failures.
        if fn is None or deployment.status != STATUS_ERROR:
            return heuristic
        try:
            ai = await fn(deployment.log, deployment.status, deployment.error)
        except Exception:  # AI enrichment is best-effort — never fail the endpoint
            return heuristic
        return ai or heuristic

    async def explain_deployment(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        deployment_id: str,
        *,
        diagnoser: "BuildDiagnoser | None | object" = _UNSET,
    ):
        """Tenant-scoped diagnosis: load the deployment, then diagnose it (or None if absent)."""
        deployment = await self.get_deployment_for_tenant(session, tenant_id, deployment_id)
        if deployment is None:
            return None
        return await self.diagnose_deployment(deployment, diagnoser=diagnoser)

    async def page_of_deployments(
        self, session: AsyncSession, tenant_id: str | None, *, project: str | None = None,
        environment_id: str | None = None, since: datetime | None = None, limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Deployment], int]:
        """Newest first, and how many there are in all. ``project`` is an app's stack name."""
        wanted = [Deployment.tenant_id == (tenant_id or ""), Deployment.removed_at.is_(None)]
        if project is not None:
            wanted.append(Deployment.project == project)
        if environment_id is not None:
            wanted.append(
                Deployment.project.in_(
                    select(WorkspaceApp.external_id).where(
                        WorkspaceApp.tenant_id == (tenant_id or ""),
                        WorkspaceApp.environment_id == environment_id,
                    )
                )
            )
        if since is not None:
            # SQLite keeps no time zone: what is stored is UTC.
            since = since.replace(tzinfo=since.tzinfo or UTC).astimezone(UTC)
            wanted.append(Deployment.created_at >= since)
        total = await session.scalar(select(func.count()).select_from(Deployment).where(*wanted))
        rows = await session.scalars(
            select(Deployment).where(*wanted).order_by(Deployment.created_at.desc())
            .offset(offset).limit(limit)
        )
        return list(rows), int(total or 0)
