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
from app.models import AdminUser, Deployment, Environment, TenantResource, UnfinishedInstall
from app.models.deployment import BUILDER_TEMPLATE, STATUS_BUILDING
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.models.workspace import KIND_APP, WorkspaceApp
from app.modules.apps.installing import Installation
from app.modules.domains.service import DomainsService
from app.modules.workspaces.service import WorkspaceService, never_mind
from app.services import kept_data
from app.services.app_catalog import (
    AppCatalog,
    AppTemplate,
    normalize_compose_for_engine,
    refused_templates,
    render_service_vars,
)
from app.services.app_origin import app_origin
from app.services.app_turns import (
    being_installed,
    button_works,
    is_being_installed,
    refuse_while_installed,
    refuse_while_restored,
)
from app.services.audit import record
from app.services.compose_guard import why_refused
from app.services.compute import ComputeSample, parse_compute_samples
from app.services.deployment_history import forget_app, is_being_deployed, remove_app_data
from app.services.docker_engine import DockerEngine, DockerEngineError, sanitize_project_name
from app.services.edge import apply_edge
from app.services.limits import apply_resource_limits
from app.services.placement import (
    ensure_nothing_there,
    ensure_stack_name_free,
    placement_environment,
    strangers_there,
    taken,
)
from app.services.quota import QuotaService
from app.services.removals import data_is_gone
from app.services.shelf import not_yet
from app.services.stack_names import stack_owner
from app.services.tenant_resources import TenantResourceFilter

logger = logging.getLogger(__name__)

NOT_FOUND = "App not found."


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
        templates = [t for t in templates if t.slug not in refused and t.slug not in not_yet()]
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
        stack = sanitize_project_name(project)
        allowed = await TenantResourceFilter(session, tenant_id).is_resource_accessible(
            provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP, external_id=stack
        )
        if not allowed:
            raise DockerEngineError(message="Your team has no app of this name.", code=403)
        # The platform's own team may touch every team's apps, but the server also has stacks that
        # aren't the panel's.
        if await stack_owner(session, stack) is None:
            raise DockerEngineError(message=NOT_FOUND, code=404)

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
        by: AdminUser | None = None,
        wait: bool = True,
    ) -> dict:
        """What can be refused is refused here. The rest goes on in the background, and its deployment
        says how far it is. With ``wait`` this returns, or raises, when it has ended."""
        work = await self._begin(
            session, tenant_id, slug=slug, name=name, domain=domain, environment_id=environment_id, by=by
        )
        return await self._answer(work, environment_id or "", wait=wait)

    async def install_into_new_project(
        self, session: AsyncSession, tenant_id: str, project_name: str, *, actor: str,
        slug: str, name: str | None = None, domain: str | None = None, by: AdminUser | None = None,
        wait: bool = True,
    ) -> dict:
        """Installs it into a project made for it, which goes again when the app is refused. One that
        fails later stays there, with why, and can be tried again."""
        self._require_actions()
        made = await WorkspaceService(session).start_project(tenant_id, name=project_name, actor=actor)
        await session.commit()
        try:
            work = await self._begin(
                session, tenant_id, slug=slug, name=name, domain=domain, environment_id=made.environment_id, by=by
            )
        except BaseException:
            # What is open here would keep the undoing from saving.
            await session.rollback()
            await never_mind(made, actor=actor)
            raise
        try:
            answer = await self._answer(work, made.environment_id, wait=wait)
        except DockerEngineError as exc:
            kept = f"{exc.message.rstrip('.')}. Its project '{made.slug}' is there: try again in it."
            raise DockerEngineError(message=kept, code=exc.code) from exc
        return answer | {"placed_in": made.slug}

    @staticmethod
    async def _answer(work: Installation, environment_id: str, *, wait: bool) -> dict:
        if wait:
            await work.finish()
        return {
            "ok": True, "project": work.project, "domain": work.domain, "deployment_id": work.deployment_id,
            "environment_id": environment_id,
        }

    async def _begin(
        self, session: AsyncSession, tenant_id: str | None, *, slug: str, name: str | None,
        domain: str | None, environment_id: str | None, by: AdminUser | None,
    ) -> Installation:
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

        if reason := not_yet().get(slug):
            raise DockerEngineError(message=f"This app can't be installed yet. {reason}", code=422)

        project = sanitize_project_name(name or slug)
        if is_being_installed(project):
            if await stack_owner(session, project) == (tenant_id or ""):
                refuse_while_installed(project)
            raise DockerEngineError(message=taken(project), code=409)
        with being_installed(project):
            return await self._install(
                session, tenant_id, project, template, compose, domain=domain, placement=placement, by=by
            )

    async def _install(
        self, session: AsyncSession, tenant_id: str | None, project: str, template: AppTemplate,
        compose: str, *, domain: str | None, placement: Environment | None, by: AdminUser | None,
    ) -> Installation:
        await ensure_stack_name_free(session, tenant_id, project, verb="installed")
        await ensure_nothing_there(self.engine, tenant_id, project)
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
        work = Installation(
            self.engine, tenant_id=tenant_id, project=project, template=template, compose=compose, env=env,
            domain=resolved_domain, record_id=reserved, take_back=lambda: self.take_back(tenant_id, project),
        )
        # What was tried under this name before isn't its history.
        await forget_app(session, tenant_id, project)
        # builder="app" marks it as an app from the marketplace: no git fields, no rollback.
        deployment = Deployment(
            tenant_id=tenant_id or "", project=project, status=STATUS_BUILDING, builder=BUILDER_TEMPLATE,
            image=template.slug, domain=resolved_domain,
            port=int(template.port) if str(template.port).isdigit() else 0,
            started_by=(by.full_name or by.email) if by else "",
            steps=work.steps.view(), log="\n".join(work.log),
        )
        session.add(deployment)
        await session.flush()
        work.deployment_id = deployment.id
        if by is not None:
            record(session, by, "app.install", project, template.slug)
        # Images can take minutes to come, and nobody else can save anything while this is open.
        await session.commit()
        await work.begin()
        return work

    async def take_back(self, tenant_id: str | None, project: str) -> None:
        """Off the server first: the name is only free once nothing is left under it. What it wrote was
        made with passwords that nobody will see again, and would be in the way of a second try. The
        name was free of volumes before, so all of them are its own."""
        await self.engine.remove_stack(project, volumes=True)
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
            # One whose installation is on record stays in its project, with the log that says why.
            if await app_origin(session, tenant_id, project) is None:
                await session.execute(
                    delete(WorkspaceApp).where(
                        WorkspaceApp.tenant_id == (tenant_id or ""), WorkspaceApp.external_id == project
                    )
                )

    async def control_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, project: str, action: str
    ) -> dict:
        self._require_actions()
        await self._ensure_app_access(session, tenant_id, project)
        stack = sanitize_project_name(project)
        refuse_while_installed(stack)
        work = {
            "start": self.engine.start_stack, "stop": self.engine.stop_stack,
            "restart": self.engine.restart_stack,
        }.get(action)
        if work is None:
            raise DockerEngineError(message=f"Unknown action '{action}'.", code=400)

        async def deployed() -> bool:
            # The platform's own team may press the buttons of every team's apps.
            owner = await stack_owner(session, stack)
            return await is_being_deployed(session, tenant_id if owner is None else owner, stack)

        async with button_works(stack, deployed):
            logger.info("'%s' requested for app stack '%s' (tenant %s)", action, project, tenant_id)
            return await work(project)

    async def remove_for_tenant(
        self, session: AsyncSession, tenant_id: str | None, project: str, *, volumes: bool = False
    ) -> dict:
        self._require_actions()
        from app.modules.deploys.records import preview_of
        from app.modules.deploys.running import nothing_deploys
        from app.modules.deploys.service import DeploysService

        clean_project = sanitize_project_name(project)
        preview = await preview_of(session, tenant_id, clean_project)
        if preview is None and not await self._is_on_record(session, tenant_id, clean_project):
            await self._ensure_app_access(session, tenant_id, clean_project)
            # For another team, which only the platform's own may do. All that goes is that team's.
            tenant_id = await stack_owner(session, clean_project)
            preview = await preview_of(session, tenant_id, clean_project)
        if preview is not None:
            # What it keeps is its own and was empty at its start. Left behind, it would hold its name
            # back at the next push.
            await DeploysService().remove_previews(session, [preview])
            return {"ok": True, "project": clean_project}
        refuse_while_restored(clean_project)
        refuse_while_installed(clean_project)
        logger.info("removing app stack '%s' (volumes=%s, tenant %s)", clean_project, volumes, tenant_id)
        async with nothing_deploys(tenant_id, clean_project):
            if await self._is_on_record(session, tenant_id, clean_project):
                result = await self._remove(session, tenant_id, clean_project, volumes=volumes)
            elif await stack_owner(session, clean_project) is None:
                # Its first deployment failed meanwhile and gave its place back.
                await self._forget(session, tenant_id, clean_project)
                result = {"ok": True, "project": clean_project}
            else:  # Somebody has removed it, and the name is another team's by now.
                raise DockerEngineError(message=NOT_FOUND, code=404)
            await session.commit()
        return result

    async def forget_never_ran(
        self, session: AsyncSession, tenant_id: str | None, project: str
    ) -> None:
        """An app without a place in the plan: its first deployment failed, and nothing of it is on the
        server. Call with nothing written in ``session``, as a deployment that is stopped writes too.
        It saves."""
        from app.modules.deploys.running import nothing_deploys

        # Before anything is stopped, and again with its turn.
        await self._refuse_on_record(session, tenant_id, project)
        async with nothing_deploys(tenant_id, project):
            await self._refuse_on_record(session, tenant_id, project)
            await self._forget(session, tenant_id, project)
            await session.commit()

    async def _refuse_on_record(self, session: AsyncSession, tenant_id: str | None, project: str) -> None:
        if await self._is_on_record(session, tenant_id, project):
            raise DockerEngineError(
                message=f"{project} was deployed again meanwhile. Reload the page and look first.", code=409
            )

    async def _forget(self, session: AsyncSession, tenant_id: str | None, project: str) -> None:
        """With the turn of the app. The addresses it got meanwhile have a route, which would lead to the
        next app of this name."""
        from app.modules.deploys.records import previews_of
        from app.modules.deploys.service import DeploysService

        await DeploysService().remove_previews(session, await previews_of(session, tenant_id, project))
        await DomainsService.for_request(self.request).remove_app(session, tenant_id, project)
        quota = QuotaService(session, tenant_id or "")
        await quota.wait_turn()
        while late := await previews_of(session, tenant_id, project):
            await session.commit()
            await DeploysService().remove_previews(session, late)
            await quota.wait_turn()
        # What was deployed while Docker worked waits for this, and ends. A template or an import that
        # took the name doesn't.
        if is_being_installed(project) or not await is_being_deployed(session, tenant_id, project):
            await self._refuse_on_record(session, tenant_id, project)
        await quota.release(project)
        await remove_app_data(session, tenant_id, project)

    @staticmethod
    async def _is_on_record(session: AsyncSession, tenant_id: str | None, project: str) -> bool:
        return await session.scalar(
            select(TenantResource.id).where(
                TenantResource.tenant_id == (tenant_id or ""),
                TenantResource.provider == PROVIDER_DOCKER,
                TenantResource.resource_type == RESOURCE_TYPE_APP,
                TenantResource.external_id == project,
            ).limit(1)
        ) is not None

    async def _remove(
        self, session: AsyncSession, tenant_id: str | None, clean_project: str, *, volumes: bool
    ) -> dict:
        from app.modules.deploys.records import previews_of
        from app.modules.deploys.service import DeploysService

        previews = await previews_of(session, tenant_id, clean_project)
        await DeploysService().remove_previews(session, previews)
        environment_id = await self._environment_of(session, tenant_id, clean_project)
        result: dict = {"ok": True, "project": clean_project}
        left: list[str] = []
        if await self._may_be_its_own(session, tenant_id, clean_project):
            had = await self.engine.stack_volumes(clean_project)
            result = await self.engine.remove_stack(clean_project, volumes=volumes)
            left = await self._volumes_left(had, remove=volumes)
        if left:
            await kept_data.keep(session, tenant_id, clean_project, environment_id, left)
        await DomainsService.for_request(self.request).remove_app(session, tenant_id, clean_project)
        # A push that comes now either still finds the app, and goes with it, or finds that it is gone.
        quota = QuotaService(session, tenant_id or "")
        await quota.wait_turn()
        while late := await previews_of(session, tenant_id, clean_project):
            await session.commit()
            await DeploysService().remove_previews(session, late)
            await quota.wait_turn()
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

    async def _may_be_its_own(
        self, session: AsyncSession, tenant_id: str | None, project: str
    ) -> bool:
        """An app that never was live may have nothing on the server, and somebody else a stack of its
        name. A stack that was given to the team is its own."""
        from app.modules.deploys.records import was_deployed, was_live

        return (
            not await was_deployed(session, tenant_id, project)
            or await was_live(session, tenant_id, project)
            or not await strangers_there(self.engine, tenant_id, project)
        )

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
            await WorkspaceService(session).refresh()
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
