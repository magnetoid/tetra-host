"""What a deployment does once it has begun, in the background: from the code to the live app."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace

from sqlalchemy import select

from app.db import session_scope
from app.models import Tenant, WorkspaceApp
from app.models.deployment import (
    STATUS_BUILDING,
    STATUS_CANCELLED,
    STATUS_ERROR,
    STATUS_READY,
    Deployment,
    utc_now,
)
from app.modules.deploys import running
from app.modules.deploys.app_settings import AppSettingsService, without_password
from app.modules.deploys.old_images import drop_old_images
from app.modules.deploys.records import (
    give_place_back,
    place_stays,
    preview_of,
    started_something,
)
from app.modules.deploys.steps import ROLLBACK_STEPS, StepLog, Why
from app.modules.deploys.taking_over import StaysUp, TakingOver
from app.modules.deploys.tools import Tools
from app.modules.deploys.variables import AppVariables, VariablesProblem
from app.modules.deploys.variables_seen import seen, started_with
from app.services import kept_data
from app.services.app_turns import one_at_a_time
from app.services.app_volumes import AppVolumes, Volume
from app.services.builder import BuildError, Source
from app.services.code_hosts import host_of
from app.services.deploy_keys import DeployKeys, KeyProblem
from app.services.docker_engine import DockerEngineError
from app.services.notifications import DEPLOY_FAILED, DEPLOY_SUCCEEDED, NotificationService
from app.services.placement import strangers_there
from app.services.registry import is_registry_qualified
from app.services.volume_filling import VolumeFilling

logger = logging.getLogger(__name__)


def _why(exc: Exception) -> Why:
    return "variables" if isinstance(exc, VariablesProblem) else ""


def _failed(exc: Exception) -> dict[str, object]:
    """What to save about a deployment that ended with this."""
    live = {"live_at": utc_now()} if isinstance(exc, StaysUp) else {}
    return {"status": STATUS_ERROR, "error": str(exc)[:500], **live}


class DeploymentWork:
    def __init__(self, tools: Tools) -> None:
        self.tools, self.taking_over = tools, TakingOver(tools)

    async def deploy(
        self, deployment_id: str, tenant_id: str | None, *, git_url: str, ref: str, project: str,
        port: int, env_project: str | None = None, commit: str = "",
    ) -> None:
        """``env_project`` lets preview stacks inherit the PARENT app's env vars and settings
        while building/running under their own project name (stack, subdomain, limits)."""
        log: list[str] = []
        steps = StepLog(log=log)

        async def save(**fields) -> None:
            await running.to_the_end(self._set(deployment_id, log, steps=steps.view(), **fields))

        async def say(line: str) -> None:
            log.append(line)
            await save()

        try:
            # Builds share a folder, and the last push must win.
            async with one_at_a_time(project):
                await running.to_the_end(running.refuse_removed(deployment_id))
                steps.start("code")
                await save(status=STATUS_BUILDING)
                # Resolve variables (and their service references) first, so a broken
                # reference fails the deploy before a build is spent on it.
                env, variables, left_out, config, live_port, platform, access, volumes, code_host = await running.to_the_end(
                    self._read(tenant_id, env_project or project, git_url)
                )
                if volumes and env_project is None:
                    await VolumeFilling(self.tools.engine, free=lambda: 0).refuse_strangers(project, volumes)
                if variables:
                    log.append(f"→ the build gets {', '.join(variables)} (can be read in the image)")
                if left_out:
                    log.append(
                        f"! the build doesn't get {', '.join(left_out)}: secret variables and database "
                        "details would stay readable in the image, and some names aren't allowed"
                    )
                builder = self.tools.builder
                if code_host is not None:
                    way = await code_host.way_in(tenant_id or "", env_project or project)
                    # Nothing else is tried for such an app: what is at the old address may be somebody else's.
                    builder, git_url, access = builder.with_token(way.token), way.address, None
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

                build = await builder.build_from_git(
                    git_url, ref, project=project, commit=commit,
                    options=replace(config.build, variables=variables),
                    on_line=_on_build_line, on_source=on_source,
                    panel_access=code_host is not None or (platform and access is None),
                    access=access,
                    wanted_ports=[p for p in (live_port, port) if p], build_id=deployment_id[:8],
                )
                # Point of no return: from here the new version is pushed and started, so a
                # cancel now could leave a half-started stack. Stop accepting cancels.
                running.too_late_to_cancel(deployment_id)
                effective_port = build.port or port
                log.append(f"✓ built {build.image} via {build.builder}")
                # Cancel is offered while the build runs, and a push can take minutes. No step runs
                # until the check begins, so what fails in between isn't blamed on build or app.
                steps.finish()
                await save()

                # Push non-preview builds to the registry so rollback survives local
                # eviction; record the registry-qualified ref so compose can re-pull it.
                image_ref = build.image
                if env_project is None and self.tools.registry.enabled:
                    pushed = await self.tools.registry.push(build.image)
                    if pushed:
                        image_ref = pushed
                        log.append(f"✓ pushed to registry as {pushed}")
                    else:
                        log.append("⚠ registry push failed — image is local-only (rollback may not survive pruning)")

                # Persist the ref NOW (row still BUILDING): retention's in-flight guard and
                # failed-deploy cleanup both need to see which image this build owns.
                await save(
                    image=image_ref, builder=build.builder, commit=build.commit, port=effective_port,
                    variables_seen=seen(env, variables),
                )
                if env:
                    await say(f"→ injecting {len(env)} environment variable(s)")
                # Reservation made in start_deploy_for_tenant stays on success.
                domain = await self.taking_over.go_live(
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
                await drop_old_images(self.tools.registry, self.tools.keep_images, tenant_id, project)
        except asyncio.CancelledError:
            logger.info("deployment %s cancelled (project '%s')", deployment_id, project)
            steps.fail()
            log.append("✗ cancelled — the running version was left as it was")
            await save(status=STATUS_CANCELLED, error="Cancelled by user.")
            await self._release_reservation(deployment_id, tenant_id, project, steps)
            raise
        except running.AppRemoved:
            steps.fail()
            log.append("✗ the app was removed")
            await save(status=STATUS_CANCELLED, error="The app was removed.")
        except (BuildError, DockerEngineError, KeyProblem) as exc:
            logger.warning("deployment %s failed for project '%s': %s", deployment_id, project, exc)
            steps.fail(_why(exc))
            log.append(f"✗ {exc}")
            await save(**_failed(exc))
            await self._release_reservation(deployment_id, tenant_id, project, steps)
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
            await self._release_reservation(deployment_id, tenant_id, project, steps)
            if env_project is None:
                await self._notify_deploy(
                    tenant_id, project, deployment_id, DEPLOY_FAILED,
                    {"status": STATUS_ERROR, "error": str(exc)[:500]},
                )

    async def _read(self, tenant_id: str | None, app: str, git_url: str):
        """What a build and its app are made with."""
        async with session_scope() as session:
            own = AppVariables(session, tenant_id, app)
            env = await own.filled_in()
            variables, left_out = await own.for_build(env)
            settings = AppSettingsService(session)
            config = await settings.get(tenant_id, app)
            # A push only knows the port its hook was made with, so the app's own is first.
            live_port = await settings.live_port(tenant_id, app)
            # Whose app it is counts, not who started it: its team reads what is built.
            owner = await session.get(Tenant, tenant_id) if tenant_id else None
            platform = owner is not None and owner.is_platform_scope
            # The team's own key for this repository, if it has one, and then nothing else.
            access = await DeployKeys(session, self.tools.builder).access(tenant_id or "", git_url)
            volumes = await AppVolumes(session).all(tenant_id, app)
            code_host = await host_of(session, tenant_id, app)
        return env, variables, left_out, config, live_port, platform, access, volumes, code_host

    async def roll_back(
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
                await running.refuse_removed(deployment_id)
                # Only while it waits: there is no build to cancel.
                running.too_late_to_cancel(deployment_id)
                await self._start_image(
                    deployment_id, tenant_id, project=project, image=image, port=port,
                    log=log, steps=steps, save=save, say=say,
                )
        except running.AppRemoved:
            steps.fail()
            log.append("✗ the app was removed")
            await save(status=STATUS_CANCELLED, error="The app was removed.")
        except (BuildError, DockerEngineError) as exc:
            steps.fail(_why(exc))
            log.append(f"✗ {exc}")
            await save(**_failed(exc))
        except Exception as exc:  # never leave a deployment stuck in "building"
            steps.fail()
            log.append(f"✗ unexpected: {exc}")
            await save(status=STATUS_ERROR, error=str(exc)[:500])

    async def _start_image(
        self, deployment_id: str, tenant_id: str | None, *, project: str, image: str, port: int,
        log: list[str], steps: StepLog, save: Callable[..., Awaitable[None]],
        say: Callable[[str], Awaitable[None]],
    ) -> None:
        running.ends_with_app(deployment_id)()
        log.append(f"→ rolling back to {image}")
        steps.start("health")
        await save(status=STATUS_BUILDING)
        if not await self.tools.registry.image_exists(image):
            if is_registry_qualified(image):
                log.append("→ image not present locally — pulling from registry")
                await save()
                if not await self.tools.registry.pull(image):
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
                    if self.tools.registry.enabled
                    else "no registry is configured to restore it"
                )
                raise DockerEngineError(
                    message="Rollback image was evicted from the host and "
                    f"{reason} — redeploy from git instead.",
                    code=409,
                )
        async with session_scope() as session:
            env = await AppVariables(session, tenant_id, project).filled_in()
            await started_with(session, deployment_id, env)
        async with session_scope() as session:
            config = await AppSettingsService(session).get(tenant_id, project)
        domain = await self.taking_over.go_live(
            deployment_id, tenant_id, project=project, image=image, port=port, env=env,
            config=config, steps=steps, say=say,
        )
        log.append("✓ rolled back" + (f" — live at https://{domain}" if domain else ""))
        await save(status=STATUS_READY, image=image, port=port, domain=domain, live_at=utc_now())

    def go_on(self, deployment_id: str) -> None:
        """Finish a deployment that the panel stopped in while it replaced the old version."""
        running.start(self._go_on(deployment_id), deployment_id=deployment_id)

    async def _go_on(self, deployment_id: str) -> None:
        async with session_scope() as session:
            row = await session.get(Deployment, deployment_id)
            assert row is not None
            tenant_id, project, image, port = row.tenant_id, row.project, row.image, row.port
            log, steps = [*row.log.split("\n"), "→ the panel restarted here, going on"], StepLog.saved(row.steps)
            preview = await preview_of(session, tenant_id, project)
            env_project = preview.project if preview else project
            config = await AppSettingsService(session).get(tenant_id, env_project)

        async def say(line: str) -> None:
            log.append(line)
            await self._set(deployment_id, log, steps=steps.view())

        try:
            async with one_at_a_time(project), self._awake_after_all(tenant_id, project):
                await running.refuse_removed(deployment_id)
                async with session_scope() as session:
                    env = await AppVariables(session, tenant_id, env_project).filled_in()
                    await started_with(session, deployment_id, env)
                version = await self.taking_over.version(tenant_id, project, image, port, env, env_project)
                if warning := await self.taking_over.prepare_edge():
                    log.append(warning)
                domain = await self.taking_over.replace_running(deployment_id, tenant_id, version, config, say)
                if warning := await self.taking_over.connect_domains(tenant_id, project):
                    log.append(warning)
                steps.finish()
                log.append(f"✓ live at https://{domain}" if domain else "✓ running")
                await self._set(
                    deployment_id, log, steps=steps.view(), status=STATUS_READY, domain=domain,
                    live_at=utc_now(),
                )
        except Exception as exc:  # never leave a deployment stuck in "building"
            logger.warning("deployment %s could not go on after a restart: %s", deployment_id, exc)
            steps.fail(_why(exc))
            removed = isinstance(exc, running.AppRemoved)
            error = "The app was removed." if removed else str(exc)[:500]
            log.append(f"✗ {error}")
            ended = {"status": STATUS_CANCELLED, "error": error} if removed else _failed(exc)
            await self._set(deployment_id, log, steps=steps.view(), **ended)
            await self._release_reservation(deployment_id, tenant_id, project, steps)

    @asynccontextmanager
    async def _awake_after_all(self, tenant_id: str | None, project: str) -> AsyncIterator[None]:
        """The panel may have stopped while it had the app stopped, to copy its files. When the
        deployment fails now, the app must run all the same."""
        try:
            yield
        except running.AppRemoved:
            raise
        except Exception:
            async with session_scope() as session:
                keeps_files = await AppVolumes(session).all(tenant_id, project)
            try:
                app = await self.tools.engine.newest_container(project) if keeps_files else None
                if app and app.state == "exited":
                    await self.tools.engine.start_stack(project)
            except DockerEngineError as exc:
                logger.warning("'%s' couldn't be started again: %s", project, exc)
            raise

    async def _set(self, deployment_id: str, log: list[str], *, status: str | None = None, **fields) -> None:
        if running.panel_stops():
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

    async def _release_reservation(
        self, deployment_id: str, tenant_id: str | None, project: str, steps: StepLog
    ) -> None:
        """A deployment failed. An app that never was live gives its place and its name back, once
        nothing of it is on the server. While Docker keeps it there the app keeps both, and can be
        deployed again or removed. Whoever removes it gives them back too."""
        if running.panel_stops() or running.is_removed(deployment_id):
            return
        if not await self._off_the_server(tenant_id, project, started=steps.began("live")):
            return
        left = await self._volumes_left(tenant_id, project)
        # The session of the request is closed by now.
        async with session_scope() as session:
            if left and not await place_stays(session, tenant_id, project):
                environment = await session.scalar(
                    select(WorkspaceApp.environment_id).where(
                        WorkspaceApp.tenant_id == (tenant_id or ""), WorkspaceApp.external_id == project
                    )
                )
                await kept_data.keep(session, tenant_id, project, environment or "", left)
            await give_place_back(session, tenant_id, project, cleared=True)

    async def _off_the_server(self, tenant_id: str | None, project: str, *, started: bool) -> bool:
        """Whether nothing of an app that never was live is there. ``started``: by the version that
        fails now. Nobody else has anything under the name then. One before it may have left
        something too, but that can have been cleared by hand, and the name used."""
        async with session_scope() as session:
            if await place_stays(session, tenant_id, project):
                return False  # The one that is still to come looks after it.
            if not started and not await started_something(session, tenant_id, project):
                return True
        async with one_at_a_time(project):
            async with session_scope() as session:
                if await place_stays(session, tenant_id, project):
                    return False
                preview = await preview_of(session, tenant_id, project)
            try:
                if not started and await strangers_there(self.tools.engine, tenant_id, project):
                    return True
                # What a preview keeps was made for it. Its app's volumes are the ones on record.
                await self.tools.engine.remove_stack(project, volumes=preview is not None)
            except DockerEngineError as exc:
                logger.warning("what a failed first version of '%s' left couldn't be removed: %s", project, exc)
                return False
        return True

    async def _volumes_left(self, tenant_id: str | None, project: str) -> list[str]:
        """Before the name of an app that never was live is given back: its volumes, or another
        team's app would get them with the name. Those that no version has had are deleted."""
        async def volumes_to_go() -> list[Volume]:
            async with session_scope() as session:
                if await place_stays(session, tenant_id, project):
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
            owners = await self.tools.engine.owners_of(names)
            mine = [name for name in names if owners.get(name) == project]
            unused = {v.docker_name(project) for v in volumes if not v.used}
            await self.tools.engine.remove_volumes([name for name in mine if name in unused])
            return await self.tools.engine.existing_volumes(mine) if mine else []
        except DockerEngineError as exc:
            logger.warning("couldn't see which volumes of '%s' are left: %s", project, exc)
            return names
