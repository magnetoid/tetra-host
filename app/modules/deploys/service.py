"""Deployments of apps from Git: what a person, a push or the API can ask for.

Each request writes a queued ``Deployment`` and answers with its id at once. ``by`` is the person who
asked, for the audit log; a push has nobody. The rest happens in the
background: ``work.py`` builds the image, ``taking_over.py`` puts it in the place of the version
that runs, and the row says how far it is. Needs ``ENABLE_PROVIDER_ACTIONS``.
"""

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable

from fastapi import Request
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import AdminUser, PreviewEnv, TenantResource, WorkspaceApp
from app.models.deployment import (
    BUILDER_TEMPLATE,
    KIND_DEPLOYMENT,
    KIND_MADE_LIVE,
    KIND_ROLLBACK,
    STATUS_CANCELLED,
    STATUS_ERROR,
    STATUS_QUEUED,
    STATUS_READY,
    Deployment,
)
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.models.workspace import KIND_APP
from app.modules.deploys import running
from app.modules.deploys.app_settings import (
    AppSettingsService,
    require_git_address,
    without_password,
)
from app.modules.deploys.records import (
    deployment_of,
    give_place_back,
    history,
    preview_of,
    was_live,
)
from app.modules.deploys.tools import Tools
from app.modules.deploys.work import DeploymentWork
from app.modules.workspaces.service import WorkspaceService
from app.services.app_origin import refuse_other_origins
from app.services.audit import record
from app.services.deployment_history import drop_other_hooks, forget_app
from app.services.docker_engine import DockerEngineError, sanitize_project_name
from app.services.placement import (
    ensure_nothing_there,
    ensure_stack_name_free,
    placement_environment,
    strangers_there,
)
from app.services.quota import QuotaService
from app.services.stack_names import LONGEST_NAME, STARTING

logger = logging.getLogger(__name__)

# Saves what belongs to a new app in the same transaction, given its stack's name.
Together = Callable[[AsyncSession, str], Awaitable[None]]


def preview_project_name(project: str, branch: str) -> str:
    """Vercel-style preview stack name: ``blog`` + ``feat/login`` → ``blog-git-feat-login``.
    One too long for an address is cut, and a hash keeps two such branches apart."""
    name = sanitize_project_name(f"{project}-git-{branch}").replace(STARTING, "-next-")
    if len(name) <= LONGEST_NAME:
        return name
    end = hashlib.sha256(f"{project}\0{branch}".encode()).hexdigest()[:8]
    return f"{name[:LONGEST_NAME - len(end) - 1].rstrip('-_')}-{end}".replace(STARTING, "-next-")


def _name(by: AdminUser | None) -> str:
    return by.full_name if by else ""


def _written_down(
    session: AsyncSession, by: AdminUser | None, action: str, stack: str, ref: str = "", commit: str = ""
) -> None:
    if by is not None:
        record(session, by, action, stack, ", ".join(filter(None, (ref, commit[:7]))))


class DeploysService:
    def __init__(self, request: Request | None = None) -> None:
        self.tools = Tools()
        self.work = DeploymentWork(self.tools)

    def _require_actions(self) -> None:
        if not self.tools.actions_enabled:
            raise DockerEngineError(
                message="Provider actions are disabled (ENABLE_PROVIDER_ACTIONS=false).", code=403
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
        by: AdminUser | None = None,
        together: Together | None = None,
    ) -> str:
        """Create + commit a queued Deployment, kick off the background build, return its id.

        Atomically reserves a quota slot BEFORE the background task is scheduled.
        QuotaExceeded propagates to the caller (→ 402 handler); no task is created.
        With ``environment_id`` the new service is recorded in that environment (ADR 0019).
        ``together`` saves what belongs to the new app in the same transaction, given its stack's name.
        """
        self._require_actions()
        require_git_address(git_url)
        project = sanitize_project_name(name)
        async with session_scope() as session:
            await placement_environment(session, tenant_id, environment_id)
            await ensure_stack_name_free(session, tenant_id, project, verb="deployed")
        await ensure_nothing_there(self.tools.engine, tenant_id, project)
        async with session_scope() as session:
            placement = await placement_environment(session, tenant_id, environment_id)
            # Atomically check quota and reserve BEFORE the build is scheduled.
            # QuotaExceeded is not caught here — it rolls back and propagates.
            # Per-app allocation is plan-derived (larger tiers → larger cgroup
            # caps when it is started), floored at the global defaults.
            quota = QuotaService(session, tenant_id or "")
            allocation = await quota.plan_allocation()
            await quota.check_and_reserve(project, allocation, name)
            await forget_app(session, tenant_id, project)
            await drop_other_hooks(session, tenant_id, project, git_url)
            if together is not None:
                await together(session, project)

            deployment = Deployment(
                tenant_id=tenant_id or "", project=project, git_url=git_url, ref=ref,
                status=STATUS_QUEUED, port=port, started_by=_name(by),
            )
            session.add(deployment)
            _written_down(session, by, "deploy.start", project, f"{without_password(git_url).partition('?')[0]}, {ref}")
            await session.flush()
            deployment_id = deployment.id
            if placement is not None:
                await WorkspaceService(session).place(
                    placement, project, kind=KIND_APP, name=project
                )
        logger.info(
            "deployment %s queued for project '%s' (tenant %s)", deployment_id, project, tenant_id
        )
        running.start(
            self.work.deploy(
                deployment_id, tenant_id, git_url=git_url, ref=ref, project=project, port=port
            ),
            deployment_id=deployment_id, cancellable=True,
        )
        return deployment_id

    async def cancel_for_tenant(
        self, tenant_id: str | None, deployment_id: str, *, by: AdminUser | None = None,
        wait_seconds: float = 10.0,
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
            if deployment.builder == BUILDER_TEMPLATE and deployment.status not in running.TERMINAL_STATES:
                raise DockerEngineError(
                    message="An installation can't be cancelled. Remove the app when it is done.", code=409
                )
            if deployment.status in running.TERMINAL_STATES:
                raise DockerEngineError(
                    message=f"Deployment already finished ({deployment.status}).", code=409
                )
            task = running.task_of(deployment_id)
            if task is None:
                logger.info("marking orphaned deployment %s cancelled", deployment_id)
                running.mark_cancelled(
                    deployment, "no build was running (the panel restarted mid-deploy)"
                )
                _written_down(session, by, "deploy.cancel", deployment.project, deployment.ref)
                await give_place_back(session, tenant_id, deployment.project)
                return STATUS_CANCELLED
        if not running.may_be_cancelled(deployment_id):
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
            if task.done() and deployment.status not in running.TERMINAL_STATES:
                # Cancelled before its first step ran, so the work never saw it.
                running.mark_cancelled(deployment, "before the build started")
                await give_place_back(session, tenant_id, deployment.project)
            if deployment.status not in (STATUS_READY, STATUS_ERROR):  # It may have ended by itself.
                _written_down(session, by, "deploy.cancel", deployment.project, deployment.ref)
            return deployment.status

    async def redeploy_for_tenant(
        self, tenant_id: str | None, *, git_url: str, ref: str, project: str, port: int,
        commit: str = "", kind: str = KIND_DEPLOYMENT, by: AdminUser | None = None,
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
            await self._require_app(session, tenant_id, project)
            await refuse_other_origins(session, tenant_id, project, known=True)
            deployment = Deployment(
                tenant_id=tenant_id or "", project=project, git_url=git_url, ref=ref,
                status=STATUS_QUEUED, port=port, commit=commit, kind=kind, started_by=_name(by),
            )
            session.add(deployment)
            action = "deploy.make_live" if kind == KIND_MADE_LIVE else "deploy.again"
            _written_down(session, by, action, project, ref, commit)
            await session.flush()
            deployment_id = deployment.id
        running.start(
            self.work.deploy(
                deployment_id, tenant_id, git_url=git_url, ref=ref, project=project, port=port,
                commit=commit,
            ),
            deployment_id=deployment_id, cancellable=True,
        )
        return deployment_id

    async def deploy_again(
        self, tenant_id: str | None, project: str, *, commit: str = "", by: AdminUser | None = None
    ) -> str:
        """Deploy an app that is already there, from its own Git settings. With ``commit`` one
        that was deployed before, else the newest of its branch. Also for an app whose first
        deployment failed, and for a preview."""
        self._require_actions()
        async with session_scope() as session:
            rows = await history(session, tenant_id, project)
            if not rows:
                raise DockerEngineError(message="App not found.", code=404)
            await refuse_other_origins(session, tenant_id, project, known=True)
            self._refuse_while_running(rows)
            earlier = next((d for d in rows if d.commit == commit), None) if commit else None
            if commit and earlier is None:
                raise DockerEngineError(message="Commit not found.", code=404)
            preview = await preview_of(session, tenant_id, project)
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
                project=preview.project, port=port, commit=commit, by=by,
            )
            return deployment_id
        ref = earlier.ref if earlier else config.branch
        if reserved:
            return await self.redeploy_for_tenant(
                tenant_id, git_url=config.repository, ref=ref, project=project, port=port,
                commit=commit, by=by,
            )
        return await self._first_deploy_again(
            tenant_id, project, git_url=config.repository, ref=ref, port=port, commit=commit, by=by,
        )

    async def make_live(self, tenant_id: str | None, preview_project: str, *, by: AdminUser | None = None) -> str:
        """Build the commit of a preview again for its app. Not the preview's image: settings and
        variables can differ."""
        self._require_actions()
        async with session_scope() as session:
            preview = await preview_of(session, tenant_id, preview_project)
            live = next(
                (
                    d for d in await history(session, tenant_id, preview_project)
                    if d.status == STATUS_READY and d.commit
                ),
                None,
            )
            if preview is None or live is None:
                raise DockerEngineError(message="Nothing to make live.", code=404)
            project, commit = preview.project, live.commit
            self._refuse_while_running(await history(session, tenant_id, project))
            settings = AppSettingsService(session)
            config = await settings.get(tenant_id, project)
            port = await settings.port(tenant_id, project)
        return await self.redeploy_for_tenant(
            tenant_id, git_url=config.repository, ref=preview.branch, project=project, port=port,
            commit=commit, kind=KIND_MADE_LIVE, by=by,
        )

    async def _first_deploy_again(
        self, tenant_id: str | None, project: str, *, git_url: str, ref: str, port: int,
        commit: str, by: AdminUser | None,
    ) -> str:
        """The first deployment failed and gave its place back, so take one again."""
        async with session_scope() as session:
            await ensure_stack_name_free(session, tenant_id, project, verb="deployed")
        await ensure_nothing_there(self.tools.engine, tenant_id, project)
        async with session_scope() as session:
            quota = QuotaService(session, tenant_id or "")
            await quota.check_and_reserve(project, await quota.plan_allocation(), project)
            if not await history(session, tenant_id, project):  # Removed while Docker was asked.
                raise DockerEngineError(message="App not found.", code=404)
            deployment = Deployment(
                tenant_id=tenant_id or "", project=project, git_url=git_url, ref=ref, commit=commit,
                status=STATUS_QUEUED, port=port, started_by=_name(by),
            )
            session.add(deployment)
            _written_down(session, by, "deploy.again", project, ref, commit)
            await session.flush()
            deployment_id = deployment.id
        running.start(
            self.work.deploy(
                deployment_id, tenant_id, git_url=git_url, ref=ref, project=project, port=port,
                commit=commit,
            ),
            deployment_id=deployment_id, cancellable=True,
        )
        return deployment_id

    @staticmethod
    def _refuse_while_running(rows: list[Deployment]) -> None:
        if any(d.status not in running.TERMINAL_STATES for d in rows):
            raise DockerEngineError(message="A deployment is already running.", code=409)

    async def rollback_for_tenant(
        self, tenant_id: str | None, deployment_id: str, *, by: AdminUser | None = None
    ) -> str:
        """Instant rollback: redeploy a PRIOR successful deployment's image, no rebuild.

        Creates a new Deployment pinned to the old image and re-runs the stack with
        current env. Requires the target to be a ``ready`` deployment with a built image
        and the app to still exist (no quota re-reservation). Registry-qualified images
        (ADR 0014) are re-pulled if evicted locally; local-only images must still exist.
        """
        self._require_actions()
        async with session_scope() as session:
            # The app may be removed right now.
            await QuotaService(session, tenant_id or "").wait_turn()
            target = await deployment_of(session, tenant_id, deployment_id)
            if target is None:
                raise DockerEngineError(message="Deployment not found.", code=404)
            await refuse_other_origins(session, tenant_id, target.project)
            if target.status != STATUS_READY or not target.image:
                raise DockerEngineError(
                    message="Can only roll back to a successful deployment with a built image.",
                    code=409,
                )
            await self._require_app(session, tenant_id, target.project)
            new_deployment = Deployment(
                tenant_id=tenant_id or "", project=target.project, git_url=target.git_url,
                ref=target.ref, status=STATUS_QUEUED, port=target.port,
                image=target.image, commit=target.commit, builder=target.builder,
                kind=KIND_ROLLBACK, commit_message=target.commit_message,
                commit_author=target.commit_author, started_by=_name(by),
                variables_seen=target.variables_seen,
            )
            session.add(new_deployment)
            _written_down(session, by, "deploy.rollback", target.project, commit=target.commit)
            await session.flush()
            new_id = new_deployment.id
            project, image, port = target.project, target.image, target.port
        logger.info("rollback %s queued for project '%s' -> image %s", new_id, project, image)
        running.start(
            self.work.roll_back(new_id, tenant_id, project=project, image=image, port=port),
            deployment_id=new_id, cancellable=True,
        )
        return new_id

    # ── Preview environments (per-branch ephemeral stacks) ─────────────────
    async def deploy_preview_for_tenant(
        self, tenant_id: str | None, *, git_url: str, branch: str, project: str, port: int,
        commit: str = "", by: AdminUser | None = None,
    ) -> tuple[str, str]:
        """Deploy (or refresh) the preview environment for ``branch`` of ``project``.

        Previews are separate Tetra Engine stacks named ``{project}-git-{branch}`` on
        their own subdomain, inheriting the parent app's env vars. They bypass app
        quota but are capped by ``max_previews_per_project`` and run with default
        resource limits. Returns ``(deployment_id, preview_domain)``.
        """
        self._require_actions()
        settings = get_settings()
        asked = False
        async with session_scope() as session:
            await refuse_other_origins(session, tenant_id, project)
            if await self._preview_for(session, tenant_id, project, branch) is None:
                await self._require_app(session, tenant_id, project)
                stack, asked = preview_project_name(project, branch), True
                await ensure_stack_name_free(session, tenant_id, stack, verb="deployed")
        if asked:
            # Removing a preview deletes its volumes, so it must never get somebody's name.
            await ensure_nothing_there(self.tools.engine, tenant_id, stack, volumes_of=project)
        async with session_scope() as session:
            # The number of previews and the name are looked at below.
            await QuotaService(session, tenant_id or "").wait_turn()
            preview = await self._preview_for(session, tenant_id, project, branch)
            if preview is None and not asked:
                raise DockerEngineError(message="This preview was just removed. Try again.", code=409)
            # One that is there already keeps its name, also if it would get another one today.
            stack = preview.preview_project if preview else preview_project_name(project, branch)
            domain = f"{stack}.{self.tools.base_domain}" if self.tools.base_domain else ""
            if preview is None:
                await self._require_app(session, tenant_id, project)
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
                await ensure_stack_name_free(session, tenant_id, stack, verb="deployed")
                preview = PreviewEnv(
                    tenant_id=tenant_id or "", project=project, branch=branch,
                    preview_project=stack, domain=domain,
                )
                session.add(preview)
            deployment = Deployment(
                tenant_id=tenant_id or "", project=stack, git_url=git_url, ref=branch,
                status=STATUS_QUEUED, port=port, commit=commit, started_by=_name(by),
            )
            session.add(deployment)
            _written_down(session, by, "deploy.again", stack, branch, commit)
            await session.flush()
            preview.last_deployment_id = deployment.id
            deployment_id = deployment.id
        running.start(
            self.work.deploy(
                deployment_id, tenant_id, git_url=git_url, ref=branch, project=stack,
                port=port, env_project=project, commit=commit,
            ),
            deployment_id=deployment_id, cancellable=True,
        )
        return deployment_id, domain

    @staticmethod
    async def _preview_for(
        session: AsyncSession, tenant_id: str | None, project: str, branch: str
    ) -> PreviewEnv | None:
        return await session.scalar(
            select(PreviewEnv).where(
                PreviewEnv.tenant_id == (tenant_id or ""), PreviewEnv.project == project,
                PreviewEnv.branch == branch,
            )
        )

    @staticmethod
    async def _require_app(session: AsyncSession, tenant_id: str | None, project: str) -> None:
        """Its record is what makes an app the team's."""
        if await session.scalar(
            select(TenantResource.id).where(
                TenantResource.tenant_id == (tenant_id or ""),
                TenantResource.provider == PROVIDER_DOCKER,
                TenantResource.resource_type == RESOURCE_TYPE_APP,
                TenantResource.external_id == project,
            )
        ) is None:
            raise DockerEngineError(
                message=f"App '{project}' is not deployed; deploy it first.", code=404
            )

    async def _off_the_server(self, session: AsyncSession, preview: PreviewEnv) -> None:
        """With its volumes. What Docker can't remove keeps its name, so that it can be tried again and
        nobody else gets it. Under the name of a preview that never ran there may be something else."""
        team, stack = preview.tenant_id, preview.preview_project
        if not await was_live(session, team, stack) and await strangers_there(
            self.tools.engine, team, stack, volumes_of=preview.project
        ):
            return
        await self.tools.engine.remove_stack(stack, volumes=True)

    async def remove_previews(
        self, session: AsyncSession, previews: list[PreviewEnv], *, by: AdminUser | None = None
    ) -> None:
        """Off the server and out of the project, each one saved at once: who removes an app goes on
        with Docker, and nobody else could save meanwhile. An app that is removed takes all of its own
        along: without its push hook nothing else would ever stop them. Call with nothing written in
        ``session``: a deployment that is stopped writes too, and SQLite lets only one do so."""
        if not previews:
            return
        self._require_actions()
        for preview in previews:
            team, stack = preview.tenant_id, preview.preview_project
            async with running.nothing_deploys(team, stack):
                # GitHub tells twice that a branch is gone, and somebody may have made it again.
                if await session.scalar(select(PreviewEnv.id).where(PreviewEnv.id == preview.id)) is None:
                    continue
                await self._off_the_server(session, preview)
                quota = QuotaService(session, team)
                await quota.wait_turn()
                await forget_app(session, team, stack)
                await quota.release(stack)  # An old one may have a record of its own.
                await session.execute(
                    delete(WorkspaceApp).where(
                        WorkspaceApp.tenant_id == team, WorkspaceApp.external_id == stack
                    )
                )
                await session.delete(preview)
                _written_down(session, by, "preview.delete", stack)
                await session.commit()

    async def teardown_preview_for_branch(
        self, tenant_id: str | None, project: str, branch: str
    ) -> bool:
        """Tear down the preview for ``branch`` (webhook branch-delete path)."""
        self._require_actions()
        async with session_scope() as session:
            preview = await self._preview_for(session, tenant_id, project, branch)
            if preview is None:
                return False
            preview_id = preview.id
        return await self.delete_preview_for_tenant(tenant_id, preview_id)

    async def delete_preview_for_tenant(
        self, tenant_id: str | None, preview_id: str, *, by: AdminUser | None = None
    ) -> bool:
        """Tear down a preview by id (console/CLI delete path), tenant-scoped."""
        self._require_actions()
        async with session_scope() as session:
            preview = await session.get(PreviewEnv, preview_id)
            if preview is None or preview.tenant_id != (tenant_id or ""):
                return False
            await self.remove_previews(session, [preview], by=by)
        return True


