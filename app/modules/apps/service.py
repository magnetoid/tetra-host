"""Apps — install & control pre-defined Docker containers via the Tetra Engine (tenant-scoped).

Sits on top of the independent Docker engine (``app/services/docker_engine.py``) and the compose
catalog (``app/services/app_catalog.py``), which ships with the panel. Installed apps are recorded as
``TenantResource`` rows (provider=docker, resource_type=app) so visibility/control is tenant-isolated.
"""

import asyncio
import logging

from fastapi import Request
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import Deployment, Environment, TenantResource, UnfinishedInstall
from app.models.deployment import BUILDER_TEMPLATE, STATUS_READY
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.models.workspace import KIND_APP, WorkspaceApp
from app.modules.domains.service import DomainsService
from app.modules.workspaces.service import WorkspaceService
from app.services import kept_data
from app.services.app_catalog import (
    AppCatalog,
    AppTemplate,
    normalize_compose_for_engine,
    refused_templates,
    render_service_vars,
)
from app.services.app_turns import (
    being_installed,
    is_being_installed,
    refuse_while_filled,
    refuse_while_installed,
    refuse_while_restored,
)
from app.services.compose_guard import why_refused
from app.services.compute import ComputeSample, parse_compute_samples
from app.services.deployment_history import forget_app, remove_app_data
from app.services.docker_engine import DockerEngine, DockerEngineError, sanitize_project_name
from app.services.edge import apply_edge
from app.services.limits import apply_resource_limits
from app.services.placement import ensure_stack_name_free, placement_environment, taken
from app.services.quota import QuotaService
from app.services.removals import data_is_gone
from app.services.tenant_resources import TenantResourceFilter
from app.services.undo import undo

logger = logging.getLogger(__name__)


class InstalledApp(BaseModel):
    project: str
    name: str
    template: str = ""
    status: str = "unknown"
    domain: str = ""


def _stack_status_map(stacks: list[dict]) -> dict[str, str]:
    """Map compose project name -> status from `docker compose ls --format json`."""
    status: dict[str, str] = {}
    for stack in stacks:
        name = str(stack.get("Name") or stack.get("name") or "")
        if name:
            status[name] = str(stack.get("Status") or stack.get("status") or "")
    return status


class AppsService:
    def __init__(self, request: Request) -> None:
        self.request = request
        settings = get_settings()
        self.engine = DockerEngine(docker_bin=settings.docker_bin)
        self.catalog = AppCatalog.from_request(request)
        self.base_domain = settings.apps_base_domain
        self.actions_enabled = settings.enable_provider_actions

    def _require_actions(self) -> None:
        if not self.actions_enabled:
            raise DockerEngineError(
                message="Provider actions are disabled (ENABLE_PROVIDER_ACTIONS=false).",
                code=403,
            )

    async def list_catalog(
        self, *, search: str | None = None, category: str | None = None
    ) -> list[AppTemplate]:
        templates = await self.catalog.list_templates()
        refused = await asyncio.to_thread(refused_templates)
        templates = [t for t in templates if t.slug not in refused]
        if category:
            templates = [t for t in templates if t.category == category]
        if search:
            needle = search.strip().lower()
            templates = [
                t for t in templates
                if needle in t.name.lower()
                or needle in t.description.lower()
                or any(needle in tag.lower() for tag in t.tags)
            ]
        return templates

    async def _ensure_app_access(
        self, session: AsyncSession, tenant_id: str | None, project: str
    ) -> None:
        allowed = await TenantResourceFilter(session, tenant_id).is_resource_accessible(
            provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP, external_id=project
        )
        if not allowed:
            raise DockerEngineError(message="App is not assigned to this tenant.", code=403)

    async def list_installed_for_tenant(
        self, session: AsyncSession, tenant_id: str | None
    ) -> list[InstalledApp]:
        rows = list(
            (
                await session.scalars(
                    select(TenantResource).where(
                        TenantResource.tenant_id == (tenant_id or ""),
                        TenantResource.provider == PROVIDER_DOCKER,
                        TenantResource.resource_type == RESOURCE_TYPE_APP,
                    )
                )
            ).all()
        )
        status_map: dict[str, str] = {}
        try:
            status_map = _stack_status_map(await self.engine.list_stacks())
        except DockerEngineError:
            status_map = {}
        return [
            InstalledApp(
                project=row.external_id,
                name=row.display_name or row.external_id,
                status=(
                    "starting" if is_being_installed(row.external_id)
                    else status_map.get(row.external_id, "unknown")
                ),
                domain=f"{row.external_id}.{self.base_domain}" if self.base_domain else "",
            )
            for row in rows
        ]

    async def install_for_tenant(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        *,
        slug: str,
        name: str | None = None,
        domain: str | None = None,
        environment_id: str | None = None,
    ) -> dict:
        self._require_actions()
        placement = await placement_environment(session, tenant_id, environment_id)
        template = await self.catalog.get_template(slug)
        if template is None:
            raise DockerEngineError(message=f"Unknown app template '{slug}'.", code=404)
        compose = normalize_compose_for_engine(template.decoded_compose())
        if not compose:
            raise DockerEngineError(message="Template has no compose definition.", code=422)
        if reason := why_refused(compose):
            raise DockerEngineError(
                message=f"{template.name} can't be installed on a shared server: {reason}.", code=422
            )

        project = sanitize_project_name(name or slug)
        if is_being_installed(project):
            raise DockerEngineError(message=taken(project), code=409)
        with being_installed(project):
            return await self._install(
                session, tenant_id, project, template, compose, domain=domain, placement=placement
            )

    async def _install(
        self, session: AsyncSession, tenant_id: str | None, project: str, template: AppTemplate,
        compose: str, *, domain: str | None, placement: Environment | None,
    ) -> dict:
        await ensure_stack_name_free(session, tenant_id, project, verb="installed")
        # An app removed before the panel remembered what is left. Whose it was, nobody can say.
        if left := await self.engine.leftover_volumes(project, compose):
            logger.warning("'%s' is refused: volumes are left: %s", project, ", ".join(left))
            raise DockerEngineError(message=taken(project), code=409)

        resolved_domain = domain or (f"{project}.{self.base_domain}" if self.base_domain else "")
        # Attach Caddy routing labels + edge network (no-op unless the edge is configured).
        compose = apply_edge(compose, project=project, port=template.port)

        # Atomically reserve a quota slot BEFORE the build starts.
        # QuotaExceeded is intentionally NOT caught here — it must bubble up to the 402 handler.
        quota = QuotaService(session, tenant_id or "")
        # Per-app allocation is derived from the tenant's plan (larger tiers →
        # larger containers, floored at the global defaults).
        allocation = await quota.plan_allocation()
        # Hard cgroup caps so the stack can't starve the shared host.
        compose = apply_resource_limits(
            compose, cpu_millicores=allocation.cpu_millicores, mem_mb=allocation.mem_mb
        )
        env = render_service_vars(compose, domain=resolved_domain)
        await quota.check_and_reserve(project, allocation, template.name)
        if placement is not None:
            await WorkspaceService(session).place(
                placement, project, kind=KIND_APP, name=project, domain=resolved_domain
            )
        reserved = await session.scalar(
            select(TenantResource.id).where(
                TenantResource.tenant_id == (tenant_id or ""),
                TenantResource.provider == PROVIDER_DOCKER,
                TenantResource.resource_type == RESOURCE_TYPE_APP,
                TenantResource.external_id == project,
            )
        )
        session.add(UnfinishedInstall(record_id=reserved, kind=KIND_APP))
        # Images can take minutes to come, and nobody else can save anything while this is open.
        await session.commit()

        logger.info(
            "installing app '%s' from template '%s' (tenant %s)", project, template.slug, tenant_id
        )
        try:
            await self.engine.deploy_public_stack(project, compose, env)
            try:
                await self._record_install(session, tenant_id, project, template, resolved_domain, reserved)
            except BaseException:
                # What is open here would keep the undoing from saving.
                await session.rollback()
                raise
        except BaseException:
            # Release the reservation so a failed install leaves no orphan slot. Everything is
            # caught (not just DockerEngineError), also that the request was cancelled.
            logger.exception("app install failed for '%s' — releasing quota reservation", project)
            await undo(self.take_back(tenant_id, project))
            raise

        logger.info("app '%s' installed (domain %s)", project, resolved_domain or "none")
        return {"ok": True, "project": project, "domain": resolved_domain}

    @staticmethod
    async def _record_install(
        session: AsyncSession, tenant_id: str | None, project: str, template: AppTemplate,
        domain: str, reserved: str,
    ) -> None:
        """Record the install as a Deployment so it appears in the deployments history alongside
        git deploys. builder="app" marks it as a marketplace/compose install (no git fields, no
        rollback); the stack came up, so it's ready. Saved at once: until then it counts as
        unfinished, and a restart would take it back."""
        await forget_app(session, tenant_id, project)
        live_line = f"✓ live at https://{domain}" if domain else "✓ running"
        session.add(
            Deployment(
                tenant_id=tenant_id or "",
                project=project,
                status=STATUS_READY,
                builder=BUILDER_TEMPLATE,
                image=template.slug,
                domain=domain,
                port=int(template.port) if str(template.port).isdigit() else 0,
                log=f"→ installing {template.name}\n{live_line}",
            )
        )
        await session.execute(delete(UnfinishedInstall).where(UnfinishedInstall.record_id == reserved))
        await session.commit()

    async def take_back(self, tenant_id: str | None, project: str) -> None:
        """Off the server first: the name is only free once nothing is left under it."""
        await self._clear_failed_install(project)
        async with session_scope() as session:
            await session.execute(
                delete(UnfinishedInstall).where(
                    UnfinishedInstall.record_id.in_(
                        select(TenantResource.id).where(
                            TenantResource.tenant_id == (tenant_id or ""),
                            TenantResource.external_id == project,
                        )
                    )
                )
            )
            await QuotaService(session, tenant_id or "").release(project)
            await session.execute(
                delete(WorkspaceApp).where(
                    WorkspaceApp.tenant_id == (tenant_id or ""), WorkspaceApp.external_id == project
                )
            )

    async def _clear_failed_install(self, project: str) -> None:
        """What it wrote was made with passwords that nobody will see again, and would be in the
        way of a second try. The name was free of volumes before, so all of them are its own."""
        try:
            await self.engine.remove_stack(project, volumes=True)
        except DockerEngineError as exc:
            logger.warning("'%s' didn't start and wasn't cleared: %s", project, exc)

    async def control_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, project: str, action: str
    ) -> dict:
        self._require_actions()
        await self._ensure_app_access(session, tenant_id, project)
        refuse_while_restored(sanitize_project_name(project))
        refuse_while_installed(sanitize_project_name(project))
        refuse_while_filled(sanitize_project_name(project))
        logger.info("'%s' requested for app stack '%s' (tenant %s)", action, project, tenant_id)
        if action == "start":
            return await self.engine.start_stack(project)
        if action == "stop":
            return await self.engine.stop_stack(project)
        if action == "restart":
            return await self.engine.restart_stack(project)
        raise DockerEngineError(message=f"Unknown action '{action}'.", code=400)

    async def remove_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, project: str, *, volumes: bool = False
    ) -> dict:
        self._require_actions()
        await self._ensure_app_access(session, tenant_id, project)
        refuse_while_restored(sanitize_project_name(project))
        refuse_while_installed(sanitize_project_name(project))
        logger.info("removing app stack '%s' (volumes=%s, tenant %s)", project, volumes, tenant_id)
        from app.modules.deploys.service import DeploysService, stop_deployments

        clean_project = sanitize_project_name(project)
        await stop_deployments(tenant_id, clean_project)
        deploys = DeploysService(self.request)
        # What a preview keeps is its own and was empty at its start. Left behind, it would hold its
        # name back at the next push.
        volumes = volumes or await deploys._preview(session, tenant_id, clean_project) is not None
        previews = await deploys.list_previews_for_tenant(session, tenant_id, clean_project)
        await deploys.remove_previews(session, previews)
        environment_id = await self._environment_of(session, tenant_id, clean_project)
        had = await self.engine.stack_volumes(clean_project)
        result = await self.engine.remove_stack(project, volumes=volumes)
        left = await self._volumes_left(had, remove=volumes)
        if left:
            await kept_data.keep(session, tenant_id, clean_project, environment_id, left)
        await DomainsService.for_request(self.request).remove_app(session, tenant_id, clean_project)
        await session.execute(
            delete(TenantResource).where(
                TenantResource.tenant_id == (tenant_id or ""),
                TenantResource.provider == PROVIDER_DOCKER,
                TenantResource.resource_type == RESOURCE_TYPE_APP,
                TenantResource.external_id == clean_project,
            )
        )
        # Drop the app's deployment-history entry so it doesn't linger as "ready".
        await session.execute(
            delete(Deployment).where(
                Deployment.tenant_id == (tenant_id or ""),
                Deployment.project == clean_project,
                Deployment.builder == BUILDER_TEMPLATE,
            )
        )
        await remove_app_data(session, tenant_id, clean_project)
        if volumes and not left:
            await data_is_gone(session, tenant_id, clean_project)
        return result

    async def _volumes_left(self, had: list[str], *, remove: bool) -> list[str]:
        """When Docker can't say, they are taken to be there: a name that is free by mistake would
        give one team's data to another."""
        if not had:
            return []
        try:
            return await (self.engine.remove_volumes(had) if remove else self.engine.existing_volumes(had))
        except DockerEngineError as exc:
            logger.warning("couldn't see which of %s are left: %s", ", ".join(had), exc)
            return had

    @staticmethod
    async def _environment_of(session: AsyncSession, tenant_id: str | None, project: str) -> str:
        where = select(WorkspaceApp.environment_id).where(
            WorkspaceApp.tenant_id == (tenant_id or ""), WorkspaceApp.external_id == project
        )
        if (found := await session.scalar(where)) is None:
            await WorkspaceService(session).sync()
            await session.commit()  # Docker comes next, and nobody else could save meanwhile.
            found = await session.scalar(where)
        return found or ""

    async def logs_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, project: str, *, tail: int = 200,
        since: str = "", timestamps: bool = False,
    ) -> str:
        await self._ensure_app_access(session, tenant_id, project)
        return await self.engine.logs(project, tail=tail, since=since, timestamps=timestamps)

    async def compute_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, project: str
    ) -> list[ComputeSample]:
        """Live per-container CPU/mem/net snapshot for a tenant's app (Vercel-style)."""
        await self._ensure_app_access(session, tenant_id, project)
        raw = await self.engine.stats_for_project(project)
        return parse_compute_samples(raw)

    async def volumes_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, project: str
    ) -> list[dict]:
        """The app's volumes and bind mounts, without host paths (read-only)."""
        await self._ensure_app_access(session, tenant_id, project)
        return await self.engine.stack_mounts(project)
