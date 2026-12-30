"""Putting a new version of an app in the place of the one that runs."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import TenantResource
from app.models.deployment import STATUS_READY, Deployment, utc_now
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.deploys import running
from app.modules.deploys.app_settings import AppConfig
from app.modules.deploys.records import history, was_live
from app.modules.deploys.steps import StepLog
from app.modules.deploys.tools import Tools
from app.modules.deploys.variables_seen import started_with
from app.modules.deploys.version import Version
from app.services.app_turns import no_button_works
from app.services.app_volumes import AppVolumes
from app.services.docker_engine import DockerEngineError
from app.services.edge import app_hostname, edge_enabled
from app.services.edge_status import edge_status
from app.services.health import HealthCheckFailed, HealthCheckStopped
from app.services.placement import ensure_nothing_there
from app.services.registry import is_registry_qualified
from app.services.stack_names import STARTING
from app.services.tenant_network import tenant_network_name
from app.services.volume_filling import VolumeFilling, room_for_volumes

logger = logging.getLogger(__name__)

WENT_BACK = (
    "The new version didn't answer after it took over, so the last working version is back. "
    "The files stay as the new version left them."
)
LOST = "! the variables that version had aren't known any more, so it gets the ones that are saved"
STAYS_UP = (
    "The new version didn't answer after it took over. There is no earlier version to go back to, "
    "so it stays up."
)

PANELS_LABELS = ("tetra", "com.docker.compose")


class StaysUp(DockerEngineError):
    """The deployment failed, but its version is what runs now."""


def health_copy_name(project: str, deployment_id: str) -> str:
    """The stack that a new version is tried in. Known by the deployment, so that one left behind
    by a restart of the panel can be found."""
    return f"{project}{STARTING}{deployment_id[:8]}"


class TakingOver:
    def __init__(self, tools: Tools) -> None:
        self.tools = tools

    async def go_live(
        self, deployment_id: str, tenant_id: str | None, *, project: str, image: str, port: int,
        env: dict[str, str], config: AppConfig, steps: StepLog, say: Callable[[str], Awaitable[None]],
        settings_of: str = "",
    ) -> str:
        """Check the new version beside the old one, then replace it. Returns the address."""
        version = await self.version(tenant_id, project, image, port, env, settings_of)
        if version.network:
            await say("→ joining the private network shared with this team's databases")
        if running.is_removed(deployment_id):
            raise running.AppRemoved
        await self._refuse_labels(image)
        steps.start("health")
        await self._try_beside(deployment_id, version, config, say)
        # What fails now isn't the check's fault.
        steps.finish()
        await self._refuse_strangers(tenant_id, project, settings_of)
        steps.start("live")
        if warning := await self.prepare_edge():
            await say(warning)
        await say("→ sending visitors to the new version")
        address = await self.replace_running(deployment_id, tenant_id, version, config, say)
        if warning := await self.connect_domains(tenant_id, project):
            await say(warning)
        steps.finish()
        return address

    async def _refuse_labels(self, image: str) -> None:
        """A container gets the labels of its image too. The router and Compose go by theirs, which
        only the panel sets."""
        label = next((key for key in await self.tools.engine.labels_of(image) if key.startswith(PANELS_LABELS)), None)
        if label:
            raise DockerEngineError(
                message=f"The app's image has the label '{label}'. Labels that begin with "
                f"{' or '.join(PANELS_LABELS)} are the panel's own. Remove it from the Dockerfile, "
                "or use another base image.",
                code=422,
            )

    async def _refuse_strangers(self, tenant_id: str | None, project: str, settings_of: str) -> None:
        """What runs under the name of an app that never was live must be its own. That was asked when
        the app got its name, but a build takes minutes. From here on this version may be removed
        again when it can't be started, so nothing else may be there."""
        async with session_scope() as session:
            if await was_live(session, tenant_id, project):
                return
        await ensure_nothing_there(self.tools.engine, tenant_id, project, volumes_of=settings_of)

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
                    copy, version.image, version.volumes, say=say, check=running.ends_with_app(deployment_id)
                )
            except BaseException:
                await self.tools.health.remove(copy)
                raise
        try:
            await self.tools.health.run(
                copy, version.compose(public=False), port=version.port, path=config.health_path,
                seconds=config.health_seconds, host=self._asked_as(version), say=say,
                given_up=lambda: running.is_removed(deployment_id),
            )
        except HealthCheckStopped:
            raise running.AppRemoved from None

    def _asked_as(self, version: Version) -> str:
        """Many apps only answer to their own name."""
        return (version.own_hosts or [app_hostname(version.project) if self.tools.base_domain else ""])[0]

    async def _filling(self) -> VolumeFilling:
        return VolumeFilling(self.tools.engine, free=await room_for_volumes(self.tools.engine))

    async def prepare_edge(self) -> str:
        """The router's own network, which Docker may have lost. A router that is stopped is no
        reason not to deploy, but the log says so."""
        if not edge_enabled():
            return ""
        await self.tools.engine.ensure_network(get_settings().edge_network)
        if (await edge_status(self.tools.engine)).works is False:
            return "! visitors can't reach apps: the router isn't running on this server"
        return ""

    async def connect_domains(self, tenant_id: str | None, project: str) -> str:
        """The route of the app's own domains, in case it couldn't be made when they were proven.
        The app is live either way. Returns what to say in the log when it fails."""
        from app.modules.domains.routes_stack import DomainRoutes

        try:
            if await self._custom_hosts(tenant_id, project):
                await DomainRoutes(self.tools.engine).sync(tenant_id, project)
        except DockerEngineError as exc:
            logger.warning("own domains of '%s' not connected: %s", project, exc)
            return f"! the app's own domains aren't connected yet: {exc}"
        return ""

    async def replace_running(
        self, deployment_id: str, tenant_id: str | None, version: Version, config: AppConfig,
        say: Callable[[str], Awaitable[None]],
    ) -> str:
        """Put this version in the place of the one that runs. An app that keeps files is checked
        again then: the copy that was tried didn't have them."""
        check = running.ends_with_app(deployment_id)
        if not version.volumes:
            await self._start(deployment_id, version)
        elif version.preview:
            filling = await self._filling()
            await filling.new_ones(version.project, version.image, version.volumes, say=say, check=check)
            await self._start(deployment_id, version)
        else:
            ran = None
            try:
                async with self._with_files(tenant_id, version, say, check) as fresh:
                    ran = await self._what_runs(version.project)
                    await self._start(deployment_id, version, fresh)
                    if any(v.attached for v in version.volumes):
                        await say("→ checking the new version with the app's files")
                        await self.tools.health.answers(
                            version.project, port=version.port, path=config.health_path,
                            seconds=config.health_seconds, host=self._asked_as(version), say=say,
                            given_up=lambda: running.is_removed(deployment_id),
                        )
            except HealthCheckStopped:
                raise running.AppRemoved from None
            except HealthCheckFailed as exc:
                await say(f"✗ {exc}")
                await self._go_back(deployment_id, tenant_id, version, ran, say, check)
        return f"{version.project}.{self.tools.base_domain}" if self.tools.base_domain else ""

    async def _start(
        self, deployment_id: str, version: Version, fresh: dict[str, str] | None = None
    ) -> None:
        """After a Stop that is still working: it would stop this version."""
        await no_button_works(version.project)
        check = running.ends_with_app(deployment_id)
        check()
        await self.tools.engine.deploy_public_stack(version.project, version.compose(public=True, fresh=fresh), {})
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

    async def _what_runs(self, project: str) -> tuple[str, dict[str, str]] | None:
        """The image and the variables of the version that is about to be replaced, in case it has to
        come back. Once its container is gone, nobody knows them."""
        try:
            return await self.tools.engine.started_with(project)
        except DockerEngineError as exc:
            logger.warning("what '%s' was started with couldn't be read: %s", project, exc)
            return None

    async def _stays(self, version: Version) -> bool:
        """Whether the new version is what is there after the last one couldn't be started. When Docker
        is silent it was the last that was seen to run."""
        try:
            now = await self.tools.engine.started_with(version.project)
        except DockerEngineError:
            return True
        return now is not None and now[0] == version.image

    async def _go_back(
        self, deployment_id: str, tenant_id: str | None, version: Version,
        ran: tuple[str, dict[str, str]] | None, say: Callable[[str], Awaitable[None]],
        check: Callable[[], None],
    ) -> None:
        """Always raises: this deployment has failed, whatever runs in the end. The last version gets
        the variables that it ``ran`` with: the new ones may be what broke this one."""
        last = await self._last_working(tenant_id, version.project, but=deployment_id)
        check()
        if last is None:
            await self.connect_domains(tenant_id, version.project)
            raise StaysUp(message=STAYS_UP, code=502)
        await say(f"→ putting the last working version back ({last.commit[:7] or last.image})")
        older = replace(version, image=last.image, port=last.port)
        # After a restart of the panel the container may have been that of the new version already.
        its_own = ran is not None and ran[0] == last.image
        if ran is not None and its_own:
            older = replace(older, env=ran[1])
        else:
            await say(LOST)
        try:
            async with self._with_files(tenant_id, older, say, check) as fresh:
                await self._start(deployment_id, older, fresh)
        except DockerEngineError as exc:
            failed = StaysUp if await self._stays(version) else DockerEngineError
            raise failed(
                message="The new version didn't answer after it took over, and the last working "
                f"version couldn't be started: {exc}", code=502,
            ) from exc
        async with session_scope() as session:
            if (row := await session.get(Deployment, last.id)) is not None:
                row.live_at = utc_now()
            if not its_own:
                await started_with(session, last.id, older.env)
        await self.connect_domains(tenant_id, version.project)
        raise DockerEngineError(message=WENT_BACK, code=502)

    async def _last_working(
        self, tenant_id: str | None, project: str, *, but: str
    ) -> Deployment | None:
        """The one that was live last, if its image is still to be had."""
        async with session_scope() as session:
            rows = [
                d for d in await history(session, tenant_id, project)
                if d.status == STATUS_READY and d.image and d.id != but
            ]
        gone: set[str] = set()
        for row in sorted(rows, key=lambda d: d.live_at or d.updated_at, reverse=True):
            if row.image in gone:
                continue
            if await self.tools.registry.image_exists(row.image) or (
                is_registry_qualified(row.image) and await self.tools.registry.pull(row.image)
            ):
                return row
            gone.add(row.image)
        return None

    async def version(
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
        await self.tools.engine.ensure_network(network, labels={"tetra.tenant": tenant_id or "platform"})
        return network

    async def _custom_hosts(self, tenant_id: str | None, project: str) -> list[str]:
        """The app's proven own domains (own session — runs post-request)."""
        from app.modules.domains.verified import verified_hostnames

        async with session_scope() as session:
            return await verified_hostnames(session, tenant_id, project)
