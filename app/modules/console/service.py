"""Projects as the console shows them, put together from the index, the deployments and Docker."""

from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Request
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.config import get_settings
from app.db import session_scope
from app.models import (
    AdminUser,
    AppEnvVar,
    AuditEvent,
    DeployHook,
    Deployment,
    Domain,
    Environment,
    ManagedDatabase,
    PreviewEnv,
    TenantResource,
    WorkspaceApp,
    WorkspaceProject,
)
from app.models.deployment import STATUS_BUILDING, STATUS_QUEUED, STATUS_READY
from app.models.domain import DOMAIN_VERIFIED
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.models.workspace import ENV_PREVIEW, ENV_PRODUCTION, ENV_STAGING, KIND_APP, KIND_DATABASE
from app.modules.console import view
from app.modules.deploys.app_settings import (
    DEFAULT_PORT,
    AppConfig,
    AppSettingsService,
    clean_setting,
    shown,
)
from app.modules.deploys.service import DeploysService, stop_deployments
from app.modules.workspaces.references import Reference, ServiceReferences, find_references
from app.modules.workspaces.service import WorkspaceError, WorkspaceService, slugify
from app.services import app_logs, kept_data
from app.services.app_origin import app_origin, origin_from
from app.services.app_turns import is_being_installed, one_at_a_time
from app.services.audit import record
from app.services.deployment_history import forget_app, remove_app_data
from app.services.docker_engine import LIST_STACKS_SECONDS, DockerEngineError
from app.services.plugin_state import PluginStateService
from app.services.secrets import decrypt
from app.services.stack_names import name_holder

logger = logging.getLogger(__name__)

WINDOW = timedelta(days=30)
MOST_DEPLOYMENTS = 100
LINES_ON_CARD = 5

_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ENGINES = {"postgres": "Postgres", "mysql": "MySQL", "mariadb": "MariaDB", "redis": "Redis"}
_APP_DETAIL = {
    "git": "App from Git", "imported": "Imported app", "template": "App from a template", None: "App",
}

# What each settings section holds: the name in the console, and the name in ``AppConfig``.
SECTIONS: dict[str, dict[str, str]] = {
    "git": {"repository": "repository", "branch": "branch"},
    "build": {"folder": "folder", "build": "build_command", "start": "start_command"},
    "health-check": {"path": "health_path", "seconds": "health_seconds"},
}


class ProjectNotEmpty(Exception):
    def __init__(self, left: list[str]) -> None:
        super().__init__("Remove everything in this project first.")
        self.left = left


class ReferencesInTheWay(Exception):
    """Variables that would stop working if a service left its environment."""

    def __init__(self, variables: list[str]) -> None:
        super().__init__("Change these variables first: they only work inside one environment.")
        self.variables = variables


@dataclass(frozen=True, slots=True)
class Variable:
    key: str
    value: str
    secret: bool


def _hook_url(hook_id: str) -> str:
    """Where GitHub sends a push: the panel's public address, not the one this request came in on."""
    return f"{get_settings().base_url.rstrip('/')}/api/v1/webhooks/github/{hook_id}"


class ConsoleService:
    """Everything is asked for the team of the person signed in, or for ``team``: a platform admin
    may look at the projects of another one, and change nothing there."""

    def __init__(
        self, session: AsyncSession, admin: AdminUser, request: Request, *, team: str | None = None
    ) -> None:
        self.session = session
        self.admin = admin
        self.team = team or admin.tenant_id or ""
        self.request = request
        self.workspaces = WorkspaceService(session)
        self.deploys = DeploysService(request)

    # ── Finding things ────────────────────────────────────────────

    async def refresh_index(self) -> None:
        """Place the apps and databases that no project has yet. Before anything lists them."""
        try:
            async with self.session.begin_nested():
                await self.workspaces.sync()
        except IntegrityError:
            logger.info("console: another request indexed the same rows")
        except OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
            logger.info("console: index not refreshed, another request is writing")
        # Deployments are started in a session of their own, which must not wait for this one.
        await self.session.commit()

    async def _project(self, slug: str) -> WorkspaceProject:
        project = await self.session.scalar(
            select(WorkspaceProject).where(
                WorkspaceProject.tenant_id == self.team, WorkspaceProject.slug == slug
            )
        )
        if project is None:
            raise WorkspaceError("Project not found.", 404)
        return project

    async def find_project(self, slug: str) -> WorkspaceProject:
        """One of the team's projects, for plugins that keep things of their own in it."""
        return await self._project(slug)

    async def _environment(self, project: WorkspaceProject, slug: str) -> Environment:
        env = await self.session.scalar(
            select(Environment).where(Environment.project_id == project.id, Environment.slug == slug)
        )
        if env is None:
            raise WorkspaceError("This environment no longer exists.", 404)
        return env

    async def find_environment(self, slug: str, env_slug: str) -> Environment:
        return await self._environment(await self._project(slug), env_slug)

    async def visible_services(self, env: Environment) -> list[WorkspaceApp]:
        """Without databases when their plugin is off."""
        services = await self._services([env.id])
        if await PluginStateService(self.session, get_settings()).is_on("databases", self.team):
            return services
        return [s for s in services if s.kind != KIND_DATABASE]

    async def _services(self, environment_ids: list[str]) -> list[WorkspaceApp]:
        rows = await self.session.scalars(
            select(WorkspaceApp)
            .where(WorkspaceApp.environment_id.in_(environment_ids))
            .order_by(WorkspaceApp.created_at, WorkspaceApp.name)
        )
        return list(rows)

    @staticmethod
    def _main_app(env: Environment, services: list[WorkspaceApp]) -> WorkspaceApp | None:
        apps = [s for s in services if s.environment_id == env.id and s.kind == KIND_APP]
        return next((a for a in apps if a.id == env.main_app_id), apps[0] if apps else None)

    async def _app(self, slug: str, env_slug: str, name: str | None) -> WorkspaceApp:
        """An app by its stack name, or the main app of the environment."""
        env = await self._environment(await self._project(slug), env_slug)
        services = await self._services([env.id])
        if name is None:
            app = self._main_app(env, services)
        else:
            app = next((s for s in services if s.kind == KIND_APP and s.external_id == name), None)
        if app is None:
            raise WorkspaceError("App not found.", 404)
        return app

    async def find_app(
        self, slug: str, env_slug: str, name: str | None
    ) -> tuple[Environment, WorkspaceApp | None]:
        """For plugins that show something about an app of a project. Without ``name`` the main
        app, or ``None`` when the environment has no app."""
        await self.refresh_index()
        env = await self._environment(await self._project(slug), env_slug)
        if name is None:
            return env, self._main_app(env, await self._services([env.id]))
        return env, await self._app(slug, env_slug, name)

    async def volumes(self, slug: str, env: str, name: str | None) -> view.VolumesOut:
        """The app's volumes and bind mounts, read from Docker. Members may look."""
        _, app = await self.find_app(slug, env, name)
        if app is None:
            return view.VolumesOut(app=None, note="Add an app first.", mounts=[])
        try:
            mounts = await self.deploys.engine.stack_mounts(app.external_id)
        except DockerEngineError as exc:
            logger.info("console: volumes of '%s' not read: %s", app.external_id, exc)
            raise DockerEngineError(message="The app's volumes couldn't be read just now.", code=502) from exc
        return view.VolumesOut(
            app=app.name, note="", mounts=[view.MountOut.model_validate(m) for m in mounts]
        )

    async def _stacks(self) -> dict[str, str] | None:
        """Every stack on the server and how it is, in Docker's words. ``None`` when Docker can't be asked."""
        try:
            stacks = await self.deploys.engine.list_stacks()
        except DockerEngineError as exc:
            logger.info("console: Docker didn't answer: %s", exc)
            return None
        return {str(s.get("Name") or ""): str(s.get("Status") or "") for s in stacks}

    async def _addresses(self, apps: list[WorkspaceApp]) -> dict[str, str]:
        """Where people find each app: its own domain, else the one it got from the panel."""
        own: dict[str, str] = {}
        for stack, hostname in await self.session.execute(
            select(Domain.project, Domain.hostname)
            .where(Domain.tenant_id == self.team, Domain.status == DOMAIN_VERIFIED)
            .order_by(Domain.created_at)
        ):
            own.setdefault(stack, hostname)
        return {a.external_id: own.get(a.external_id) or a.domain for a in apps}

    # ── Deployments ───────────────────────────────────────────────

    def _history(self, stacks: list[str]):
        """Without the logs, which can be long."""
        return (
            select(Deployment)
            .options(defer(Deployment.log), defer(Deployment.error))
            .where(
                Deployment.tenant_id == self.team,
                Deployment.project.in_(stacks),
                Deployment.removed_at.is_(None),
            )
            .order_by(Deployment.created_at.desc())
        )

    async def _all_of(self, stack: str) -> list[Deployment]:
        return list(await self.session.scalars(self._history([stack])))

    async def _is_preview(self, stack: str) -> PreviewEnv | None:
        return await self.session.scalar(
            select(PreviewEnv).where(
                PreviewEnv.tenant_id == self.team, PreviewEnv.preview_project == stack
            )
        )

    def _can_roll_back(self, rows: list[Deployment], *, preview: bool) -> set[str]:
        """The deployments of one app whose version can be started again."""
        live = view.live_version(rows)
        if live is None or preview:
            return set()
        if origin_from({d.builder for d in rows}, has_git=True) != "git":
            return set()
        keep = self.deploys.keep_images if self.deploys.registry.enabled else 0
        kept = view.kept_images(rows, keep if keep > 0 else None) - {live.image}
        return {d.id for d in rows if d.status == STATUS_READY and d.git_url and d.image in kept}

    async def _view_one(self, deployment_id: str) -> view.DeploymentOut:
        found = await self.session.get(Deployment, deployment_id, populate_existing=True)
        if found is None or found.tenant_id != self.team or found.removed_at is not None:
            raise WorkspaceError("Deployment not found.", 404)
        rows = await self._all_of(found.project)
        preview = await self._is_preview(found.project) is not None
        allowed = found.id in self._can_roll_back(rows, preview=preview)
        await self.session.refresh(found, ["log", "error"])
        return view.view_deployment(found, can_roll_back=allowed, whole=True)

    async def deployments(self, slug: str, env: str, name: str | None) -> list[view.DeploymentOut]:
        await self.refresh_index()
        app = await self._app(slug, env, name)
        rows = await self._all_of(app.external_id)
        allowed = self._can_roll_back(rows, preview=await self._is_preview(app.external_id) is not None)
        live = view.live_version(rows)
        return [
            view.view_deployment(d, can_roll_back=d.id in allowed)
            for place, d in enumerate(rows)
            if place < MOST_DEPLOYMENTS or d is live
        ]

    async def deployment(self, slug: str, deployment_id: str) -> view.DeploymentOut:
        await self._in_project(slug, deployment_id)
        return await self._view_one(deployment_id)

    async def _in_project(self, slug: str, deployment_id: str) -> None:
        """404 unless the deployment is of an app in this project."""
        project = await self._project(slug)
        found = await self.session.scalar(
            select(Deployment.id)
            .join(
                WorkspaceApp,
                (WorkspaceApp.external_id == Deployment.project)
                & (WorkspaceApp.tenant_id == Deployment.tenant_id),
            )
            .join(Environment, Environment.id == WorkspaceApp.environment_id)
            .where(
                Deployment.id == deployment_id,
                Deployment.removed_at.is_(None),
                Environment.project_id == project.id,
            )
        )
        if found is None:
            raise WorkspaceError("Deployment not found.", 404)

    async def cancel(self, slug: str, deployment_id: str) -> view.DeploymentOut:
        await self._in_project(slug, deployment_id)
        await self.deploys.cancel_for_tenant(self.team, deployment_id)
        return await self._view_one(deployment_id)

    async def roll_back(self, slug: str, deployment_id: str) -> view.DeploymentOut:
        await self._in_project(slug, deployment_id)
        target = await self._view_one(deployment_id)
        if not target.can_roll_back:
            raise WorkspaceError("This version is no longer kept.", 409)
        return await self._view_one(
            await self.deploys.rollback_for_tenant(
                self.team, deployment_id, started_by=self.admin.full_name
            )
        )

    async def deploy(
        self, slug: str, env: str, name: str | None, commit: str
    ) -> view.DeploymentOut:
        await self.refresh_index()
        app = await self._app(slug, env, name)
        return await self._view_one(
            await self.deploys.deploy_again(
                self.team, app.external_id, commit=commit, started_by=self.admin.full_name
            )
        )

    async def make_live(self, slug: str, env: str) -> view.DeploymentOut:
        await self.refresh_index()
        app = await self._app(slug, env, None)
        return await self._view_one(
            await self.deploys.make_live(self.team, app.external_id, started_by=self.admin.full_name)
        )

    # ── Projects ──────────────────────────────────────────────────

    async def projects(self) -> list[view.ProjectSummaryOut]:
        """Each with what happened to its main app in the last 30 days, and the version that was
        live when they began."""
        await self.refresh_index()
        projects = list(
            await self.session.scalars(
                select(WorkspaceProject)
                .where(WorkspaceProject.tenant_id == self.team)
                .order_by(func.lower(WorkspaceProject.name))
            )
        )
        environments = list(
            await self.session.scalars(select(Environment).where(Environment.tenant_id == self.team))
        )
        services = await self._services([e.id for e in environments])
        production = {e.project_id: e for e in environments if e.slug == ENV_PRODUCTION}
        project_of = {e.id: e.project_id for e in environments}
        filled = {project_of[s.environment_id] for s in services}
        main = {
            project_id: app
            for project_id, env in production.items()
            if (app := self._main_app(env, services)) is not None
        }
        recent = await self._recent([a.external_id for a in main.values()])
        stacks = await self._stacks()
        addresses = await self._addresses(list(main.values()))

        out = []
        for project in projects:
            app = main.get(project.id)
            rows = recent.get(app.external_id, []) if app else []
            deployed = view.live_version(rows) is not None
            if project.id not in filled:
                state = "empty"
            elif app and deployed and stacks is None:
                state = "unknown"
            else:
                running = app and stacks and stacks.get(app.external_id, "").startswith("running")
                state = "live" if deployed and running else "stopped"
            out.append(
                view.ProjectSummaryOut(
                    slug=project.slug,
                    name=project.name,
                    address=(addresses[app.external_id] or None) if app and deployed else None,
                    state=state,
                    deployments=[view.view_deployment(d, can_roll_back=False) for d in rows],
                )
            )
        return out

    async def _recent(self, stacks: list[str]) -> dict[str, list[Deployment]]:
        since = datetime.now(UTC) - WINDOW
        ranked = (
            select(
                Deployment.id,
                func.row_number()
                .over(partition_by=Deployment.project, order_by=Deployment.created_at.desc())
                .label("place"),
            )
            .where(
                Deployment.tenant_id == self.team,
                Deployment.project.in_(stacks),
                Deployment.removed_at.is_(None),
                Deployment.status == STATUS_READY,
                Deployment.created_at < since,
            )
            .subquery()
        )
        rows = await self.session.scalars(
            self._history(stacks).where(
                or_(
                    Deployment.created_at >= since,
                    Deployment.id.in_(select(ranked.c.id).where(ranked.c.place == 1)),
                )
            )
        )
        found: dict[str, list[Deployment]] = defaultdict(list)
        for row in rows:
            found[row.project].append(row)
        return found

    async def project(self, slug: str, env_slug: str) -> view.ProjectDetailOut:
        await self.refresh_index()
        project = await self._project(slug)
        env = await self._environment(project, env_slug)
        environments = [row.environment for row in await self.workspaces.list_environments(project)]
        services = await self._services([env.id])
        main = self._main_app(env, services)
        live = await self.live_of(main.external_id) if main else None
        return view.ProjectDetailOut(
            slug=project.slug,
            name=project.name,
            environments=[self._view_environment(e) for e in environments],
            environment=self._view_environment(env),
            address=((await self._addresses([main]))[main.external_id] or None) if main and live else None,
            services=await self._view_services(services),
            main_app=main.external_id if main else None,
            live=live,
            kept_data=[
                view.KeptDataOut(id=row.id, name=row.stack, removed_at=view.aware(row.removed_at))
                for row in await kept_data.in_environments(self.session, [env.id])
            ],
        )

    async def live_of(self, stack: str) -> view.DeploymentOut | None:
        """What visitors of one app see now."""
        found = view.live_version(await self._all_of(stack))
        return view.view_deployment(found, can_roll_back=False) if found else None

    async def app(self, slug: str, env: str, name: str) -> view.AppDetailOut:
        await self.refresh_index()
        app = await self._app(slug, env, name)
        [service] = await self._view_services([app])
        parts, note = [], ""
        if service.ever_ran:
            try:
                if service.state == "unknown":  # Docker has just kept silent.
                    raise TimeoutError
                parts = view.view_parts(await asyncio.wait_for(
                    self.deploys.engine.stack_ps(app.external_id), LIST_STACKS_SECONDS
                ))
            except (DockerEngineError, TimeoutError) as exc:
                logger.info("console: parts of '%s' not read: %s", app.external_id, exc)
                note = "The server couldn't be asked for the parts just now."
        return view.AppDetailOut(
            service=service, live=await self.live_of(app.external_id), parts=parts, parts_note=note
        )

    async def _versions(self, stacks: list[str]) -> tuple[set[str], dict[str, datetime]]:
        """The apps that are being deployed, and since when each one is live."""
        rows = await self.session.execute(
            select(
                Deployment.project, Deployment.status,
                func.max(func.coalesce(Deployment.live_at, Deployment.updated_at)),
            )
            .where(
                Deployment.tenant_id == self.team, Deployment.project.in_(stacks),
                Deployment.removed_at.is_(None),
                Deployment.status.in_([STATUS_QUEUED, STATUS_BUILDING, STATUS_READY]),
            )
            .group_by(Deployment.project, Deployment.status)
        )
        deploying, live = set(), {}
        for stack, status, when in rows:
            if status == STATUS_READY:
                live[stack] = view.aware(when)
            else:
                deploying.add(stack)
        return deploying, live

    @staticmethod
    def _view_environment(env: Environment) -> view.EnvironmentOut:
        return view.EnvironmentOut(id=env.id, slug=env.slug, name=env.name, kind=env.kind)

    async def _view_services(self, services: list[WorkspaceApp]) -> list[view.ServiceOut]:
        stacks = await self._stacks()
        databases: dict[str, ManagedDatabase] = {}
        if any(s.kind == KIND_DATABASE for s in services):
            if await PluginStateService(self.session, get_settings()).is_on("databases", self.team):
                databases = {
                    db.project: db
                    for db in await self.session.scalars(
                        select(ManagedDatabase).where(ManagedDatabase.tenant_id == self.team)
                    )
                }
        apps = [s for s in services if s.kind != KIND_DATABASE]
        addresses = await self._addresses(apps)
        deploying, live = await self._versions([a.external_id for a in apps])
        out = []
        for s in services:
            if s.kind == KIND_DATABASE:
                db = databases.get(s.external_id)
                if db is None:
                    continue
                name, origin, ref = db.name, None, db.id
                detail = f"{_ENGINES.get(db.engine, db.engine)} {db.version}".strip()
            else:
                origin = await app_origin(self.session, self.team, s.external_id)
                name, detail = s.external_id, _APP_DETAIL[origin]
                ref = s.external_id
            status = "" if stacks is None else stacks.get(s.external_id, "")
            running = "running" if status.startswith("running") else "stopped"
            new = is_being_installed(s.external_id)
            state = "unknown" if stacks is None or (new and s.kind == KIND_DATABASE) else running
            ever_ran = not await self._never_ran(s)
            out.append(
                view.ServiceOut(
                    id=s.id, kind=s.kind, name=name, ref=ref, detail=detail, state=state, origin=origin,
                    address=(addresses.get(s.external_id) or None) if ever_ran else None, ever_ran=ever_ran,
                    deploying=s.external_id in deploying or (new and s.kind == KIND_APP), crashing="restarting" in status,
                    live_since=live.get(s.external_id),
                )
            )
        return out

    # ── Adding and deleting ───────────────────────────────────────

    async def create(self, name: str, repository: str, branch: str) -> view.AppAddedOut:
        WorkspaceService.ensure_can_write(self.admin)
        name = self._clean_name(name)
        source = self._clean_source(repository, branch)
        project = await self.workspaces.create_project(
            self.team, name=name, slug=await self._slug_without_letters(name), actor=self.admin.email
        )
        env = await self._environment(project, ENV_PRODUCTION)
        slug, project_id, env_id = project.slug, project.id, env.id
        await self.session.commit()
        try:
            return await self._add_app(slug, env_id, slug, source)
        except Exception:
            # Nothing was started, so the project would stay empty.
            async with session_scope() as session:
                made = await session.get(WorkspaceProject, project_id)
                if made is not None:
                    await WorkspaceService(session).delete_project(made, actor=self.admin.email)
            raise

    async def add_app(
        self, slug: str, env_slug: str, name: str, repository: str, branch: str
    ) -> view.AppAddedOut:
        env = await self._environment(await self._project(slug), env_slug)
        WorkspaceService.ensure_can_write(self.admin)
        if env.kind == ENV_PREVIEW:
            raise WorkspaceError("A preview holds only the app it was made from.", 409)
        source = self._clean_source(repository, branch)
        return await self._add_app(slug, env.id, slugify(self._clean_name(name), fallback="app"), source)

    async def _slug_without_letters(self, name: str) -> str | None:
        """Addresses have Latin letters and digits only. A name without any gets a number instead
        of being refused because of a word that nobody typed."""
        if slugify(name, fallback=""):
            return None
        taken = set(
            await self.session.scalars(
                select(WorkspaceProject.slug).where(WorkspaceProject.tenant_id == self.team)
            )
        )
        names = ("project" if n == 1 else f"project-{n}" for n in range(1, len(taken) + 2))
        return next(slug for slug in names if slug not in taken)

    @staticmethod
    def _clean_name(name: str) -> str:
        name = name.strip()
        if not name or len(name) > 120 or not name.isprintable():
            raise WorkspaceError("Enter a name of at most 120 characters.", 422)
        return name

    @staticmethod
    def _clean_source(repository: str, branch: str) -> tuple[str, str]:
        return str(clean_setting("repository", repository)), str(clean_setting("branch", branch))

    async def _add_app(
        self, slug: str, environment_id: str, wanted: str, source: tuple[str, str]
    ) -> view.AppAddedOut:
        app = await self._free_name(wanted)
        await self.session.commit()
        deployment_id = await self.deploys.start_deploy_for_tenant(
            self.team, git_url=source[0], ref=source[1], name=app, port=DEFAULT_PORT,
            environment_id=environment_id, started_by=self.admin.full_name,
        )
        return view.AppAddedOut(slug=slug, app=app, deployment_id=deployment_id)

    async def _free_name(self, wanted: str) -> str:
        """An app's name is also its name on the server, where every team's apps are."""
        wanted = wanted[:40].strip("-")
        for number in range(1, 100):
            name = wanted if number == 1 else f"{wanted}-{number}"
            taken = await name_holder(self.session, name) is not None or await self.session.scalar(
                select(WorkspaceApp.id).where(WorkspaceApp.external_id == name).limit(1)
            )
            if not taken:
                return name
        raise WorkspaceError("This name is taken. Choose another one.", 409)

    # ── One service ──────────────────────────────────────────────

    async def _service(
        self, slug: str, env_slug: str, service_id: str
    ) -> tuple[Environment, WorkspaceApp]:
        env = await self._environment(await self._project(slug), env_slug)
        service = await self.session.scalar(
            select(WorkspaceApp).where(
                WorkspaceApp.id == service_id, WorkspaceApp.tenant_id == self.team,
                WorkspaceApp.environment_id == env.id,
            )
        )
        if service is None or (
            service.kind == KIND_DATABASE
            and not await PluginStateService(self.session, get_settings()).is_on("databases", self.team)
        ):
            raise WorkspaceError("Service not found.", 404)
        return env, service

    async def _references_across(self, env: Environment, service: WorkspaceApp) -> list[str]:
        """Variables of the environment that refer to ``service``, or that it holds, as "app KEY"."""
        services = await self._services([env.id])
        name = None
        if service.kind == KIND_DATABASE:
            name = await self.session.scalar(
                select(ManagedDatabase.name).where(
                    ManagedDatabase.tenant_id == self.team, ManagedDatabase.project == service.external_id
                )
            )
        apps = [s.external_id for s in services if s.kind == KIND_APP]
        return sorted(
            f"{stack} {key}"
            for stack, key, references in await self.references_of(apps)
            if stack == service.external_id or any(r.service == name for r in references)
        )

    async def references_of(self, stacks: list[str]) -> list[tuple[str, str, list[Reference]]]:
        """The apps' variables that refer to a service, as (stack, key, references)."""
        rows = await self.session.scalars(
            select(AppEnvVar).where(AppEnvVar.tenant_id == self.team, AppEnvVar.project.in_(stacks))
        )
        return [
            (row.project, row.key, references)
            for row in rows
            if (references := find_references(decrypt(row.value) if row.value else ""))
        ]

    async def move_service(
        self, slug: str, env_slug: str, service_id: str, *, to_environment_id: str
    ) -> view.ServiceOut:
        """To another environment of this project or of another one of the team."""
        WorkspaceService.ensure_can_write(self.admin)
        env, service = await self._service(slug, env_slug, service_id)
        target = await self.session.scalar(
            select(Environment).where(
                Environment.id == to_environment_id, Environment.tenant_id == self.team
            )
        )
        if target is None:
            raise WorkspaceError("Environment not found.", 404)
        if target.kind == ENV_PREVIEW:
            raise WorkspaceError("A service can't be moved into a preview.", 422)
        if target.id != env.id:
            if blocking := await self._references_across(env, service):
                raise ReferencesInTheWay(blocking)
            if env.main_app_id == service.id:
                env.main_app_id = ""
            await self.workspaces.move_app(
                self.team, service.id, environment_id=target.id, actor=self.admin.email
            )
        return (await self._view_services([service]))[0]

    async def remove_service(
        self, slug: str, env_slug: str, service_id: str, *, confirm: str, data: bool
    ) -> None:
        """Off the server and out of the project. ``confirm`` is its name, typed. A database's
        backups go with it; an imported or template app's data only when ``data`` says so."""
        from app.modules.apps.service import AppsService
        from app.modules.databases.service import DatabasesService

        WorkspaceService.ensure_can_write(self.admin)
        env, service = await self._service(slug, env_slug, service_id)
        db = None
        if service.kind == KIND_DATABASE:
            db = await self.session.scalar(
                select(ManagedDatabase).where(
                    ManagedDatabase.tenant_id == self.team, ManagedDatabase.project == service.external_id
                )
            )
        name = db.name if db else service.external_id
        if confirm.strip() != name:
            raise WorkspaceError("Type the name of the service to remove it.", 422)
        if db is not None:
            await DatabasesService().delete_for_tenant(self.session, self.team, db.id)
            record(self.session, self.admin, "database.delete", name)
        elif service.kind == KIND_APP and await self._never_ran(service):
            # Its first deployment failed and took its reservation along: nothing is on the server.
            await remove_app_data(self.session, self.team, service.external_id)
            record(self.session, self.admin, "app.remove", name)
        elif service.kind == KIND_APP:
            await self._remove_previews(service.external_id)
            await AppsService(self.request).remove_for_tenant(
                self.session, self.team, service.external_id, volumes=data
            )
            record(self.session, self.admin, "app.remove", name, "with its data" if data else "")
        if env.main_app_id == service.id:
            env.main_app_id = ""
        await self.session.delete(service)
        await self.session.flush()

    async def delete_kept_data(self, slug: str, kept_id: str, *, confirm: str) -> None:
        """What a removed app left on the server. ``confirm`` is the app's name, typed."""
        project = await self._project(slug)
        WorkspaceService.ensure_can_write(self.admin)
        self.deploys._require_actions()
        environments = [r.environment.id for r in await self.workspaces.list_environments(project)]
        rows = await kept_data.in_environments(self.session, environments)
        row = next((r for r in rows if r.id == kept_id), None)
        if row is None:
            raise WorkspaceError("Kept data not found.", 404)
        name = row.stack
        if confirm.strip() != name:
            raise WorkspaceError("Type the name of the app to delete its data.", 422)
        async with one_at_a_time(name):
            gone = await kept_data.delete(self.session, self.deploys.engine, row)
            if gone:
                record(self.session, self.admin, "app.data_delete", name)
            await self.session.commit()
        if not gone:
            raise WorkspaceError("Some of the data couldn't be deleted. Try again.", 502)

    async def _remove_previews(self, stack: str) -> None:
        """The previews of an app go before it."""
        previews = list(
            await self.session.scalars(
                select(PreviewEnv).where(PreviewEnv.tenant_id == self.team, PreviewEnv.project == stack)
            )
        )
        for preview in previews:
            await self._remove_preview(preview)

    async def _remove_preview(self, preview: PreviewEnv) -> None:
        await stop_deployments(self.team, preview.preview_project)
        try:
            await self.deploys.engine.remove_stack(preview.preview_project, volumes=True)
        except DockerEngineError as exc:
            logger.info("console: preview '%s' was already gone: %s", preview.preview_project, exc)
        await forget_app(self.session, self.team, preview.preview_project)
        for row in await self.session.scalars(
            select(WorkspaceApp).where(
                WorkspaceApp.tenant_id == self.team, WorkspaceApp.external_id == preview.preview_project
            )
        ):
            await self.session.delete(row)
        await self.session.delete(preview)
        # Its stack is gone. What is taken down next takes time, and saves in a session of its own.
        await self.session.commit()

    # ── Environments ──────────────────────────────────────────────

    async def add_environment(self, slug: str, name: str) -> view.EnvironmentOut:
        """A staging environment, empty until an app is added or moved there."""
        WorkspaceService.ensure_can_write(self.admin)
        project = await self._project(slug)
        name = name.strip()
        if not name or len(name) > 120:
            raise WorkspaceError("Enter a name of at most 120 characters.", 422)
        env = await self.workspaces.create_environment(
            project, name=name, kind=ENV_STAGING, slug=None, actor=self.admin.email
        )
        await self.session.commit()
        return self._view_environment(env)

    async def delete_environment(self, slug: str, env_slug: str) -> None:
        """An empty one, or a preview together with its app. Production stays."""
        WorkspaceService.ensure_can_write(self.admin)
        await self.refresh_index()
        env = await self._environment(await self._project(slug), env_slug)
        if env.kind == ENV_PRODUCTION:
            raise WorkspaceError("Production stays. Delete the project instead.", 409)
        if env.kind == ENV_PREVIEW:
            # Stopping and removing the preview's app is an action on the server.
            self.deploys._require_actions()
            for service in await self._services([env.id]):
                if preview := await self._is_preview(service.external_id):
                    await self._remove_preview(preview)
            await self.session.flush()
        await self.workspaces.delete_environment(env, actor=self.admin.email)
        await self.session.commit()

    async def delete(self, slug: str) -> None:
        await self.refresh_index()
        project = await self._project(slug)
        WorkspaceService.ensure_can_write(self.admin)
        services = list(
            await self.session.scalars(
                select(WorkspaceApp)
                .join(Environment, Environment.id == WorkspaceApp.environment_id)
                .where(Environment.project_id == project.id)
                .order_by(WorkspaceApp.created_at)
            )
        )
        never_ran = [s for s in services if await self._never_ran(s)]
        environments = [r.environment.id for r in await self.workspaces.list_environments(project)]
        left = [s.name for s in services if s not in never_ran] + [
            f"{row.stack} (its kept data)"
            for row in await kept_data.in_environments(self.session, environments)
        ]
        if left:
            raise ProjectNotEmpty(left)
        for service in never_ran:
            await remove_app_data(self.session, self.team, service.external_id)
            await self.session.delete(service)
        await self.session.flush()
        await self.workspaces.delete_project(project, actor=self.admin.email)

    async def _never_ran(self, service: WorkspaceApp) -> bool:
        """An app whose first deployment failed: there is nothing on the server to lose."""
        if service.kind != KIND_APP or await self._is_preview(service.external_id):
            return False
        record = await self.session.scalar(
            select(TenantResource.id).where(
                TenantResource.tenant_id == self.team,
                TenantResource.provider == PROVIDER_DOCKER,
                TenantResource.resource_type == RESOURCE_TYPE_APP,
                TenantResource.external_id == service.external_id,
            )
        )
        busy = await self.session.scalar(
            select(Deployment.id).where(
                Deployment.tenant_id == self.team,
                Deployment.project == service.external_id,
                Deployment.status.in_((STATUS_QUEUED, STATUS_BUILDING)),
            ).limit(1)
        )
        return record is None and busy is None

    # ── Settings ──────────────────────────────────────────────────

    async def general(self, slug: str, env_slug: str) -> dict[str, str]:
        project = await self._project(slug)
        env = await self._environment(project, env_slug)
        main = self._main_app(env, await self._services([env.id]))
        return {"name": project.name, "mainApp": main.external_id if main else ""}

    async def change_general(
        self, slug: str, env_slug: str, name: str | None, main_app: str | None
    ) -> dict[str, str]:
        project = await self._project(slug)
        WorkspaceService.ensure_can_write(self.admin)
        env = await self._environment(project, env_slug)
        if name is not None:
            if not name.strip():
                raise WorkspaceError("Enter a name for the project.", 422)
            await self.workspaces.rename_project(
                project, name=self._clean_name(name), actor=self.admin.email
            )
        if main_app:
            app = next(
                (s for s in await self._services([env.id]) if s.kind == KIND_APP and s.external_id == main_app),
                None,
            )
            if app is None:
                raise WorkspaceError("Choose an app of this project.", 422)
            env.main_app_id = app.id
            await self.session.flush()
        return await self.general(slug, env_slug)

    async def app_settings(
        self, slug: str, env: str, name: str | None, section: str, changes: dict[str, str]
    ) -> dict[str, str]:
        """One section, after changing what is given."""
        fields = SECTIONS.get(section)
        app = await self._app(slug, env, name)
        stack = app.external_id
        if fields is None or await app_origin(self.session, self.team, stack) != "git":
            raise WorkspaceError("These settings don't exist for this project.", 404)
        settings = AppSettingsService(self.session)
        if preview := await self._is_preview(stack):
            stack = preview.project  # A preview is built the way its app is.
            if changes:
                raise WorkspaceError("Change these settings in the app this preview was made from.", 409)
        known = {fields[key]: value for key, value in changes.items() if key in fields}
        config: AppConfig = (
            await settings.update(self.team, stack, known) if known else await settings.get(self.team, stack)
        )
        if known:
            self._audit("app.settings", stack, ", ".join(sorted(known)))
        values = shown(config)
        out = {key: str(values[field]) for key, field in fields.items()}
        if section == "git":
            out.update(await self._pushes(stack))
        return out

    async def _hooks(self, stack: str) -> list[DeployHook]:
        return list(
            await self.session.scalars(
                select(DeployHook)
                .where(DeployHook.tenant_id == self.team, DeployHook.project == stack)
                .order_by(DeployHook.created_at)
            )
        )

    async def _pushes(self, stack: str) -> dict[str, str]:
        """What a push does (nothing, deploy, or also preview other branches), and where GitHub sends it."""
        hooks = [h for h in await self._hooks(stack) if h.enabled]
        return {
            "pushes": "previews" if any(h.previews for h in hooks) else "yes" if hooks else "no",
            "pushUrl": _hook_url(hooks[-1].id) if hooks else "",
        }

    async def _git_app(self, slug: str, env: str, name: str | None) -> str:
        """The stack of an app from Git that may take pushes: not a preview."""
        WorkspaceService.ensure_can_write(self.admin)
        stack = (await self._app(slug, env, name)).external_id
        if await app_origin(self.session, self.team, stack) != "git":
            raise WorkspaceError("Only an app from Git can be deployed on a push.", 404)
        if await self._is_preview(stack):
            raise WorkspaceError("A preview follows its app. Change this in the app it was made from.", 409)
        return stack

    async def turn_on_pushes(
        self, slug: str, env: str, name: str | None, previews: bool
    ) -> tuple[dict[str, str], str]:
        """A new webhook for the app's branch, in place of any it had. The secret is shown once."""
        stack = await self._git_app(slug, env, name)
        settings = AppSettingsService(self.session)
        # Before the old hooks go: an app nobody set up reads its branch from them.
        config = await settings.keep_source(self.team, stack)
        for hook in await self._hooks(stack):
            await self.session.delete(hook)
        hook, secret = await self.deploys.create_hook_for_tenant(
            self.session, self.team, stack, git_url=config.repository, ref=config.branch,
            port=await settings.port(self.team, stack), previews=previews,
        )
        self._audit("app.pushes.on", stack, "previews" if previews else "branch only")
        await self.session.commit()
        return await self._pushes(stack), secret

    async def turn_off_pushes(self, slug: str, env: str, name: str | None) -> dict[str, str]:
        stack = await self._git_app(slug, env, name)
        await AppSettingsService(self.session).keep_source(self.team, stack)
        for hook in await self._hooks(stack):
            await self.session.delete(hook)
        self._audit("app.pushes.off", stack, "")
        await self.session.commit()
        return await self.app_settings(slug, env, name, "git", {})

    # ── Logs and variables ────────────────────────────────────────

    async def logs(
        self, slug: str, env: str, name: str | None, *,
        period: app_logs.Period | None = None, lines: int = app_logs.DEFAULT_LINES,
    ) -> view.LogsOut:
        return await self._read_logs(await self._app(slug, env, name), period, lines)

    async def _read_logs(self, app: WorkspaceApp, period: str | None, lines: int) -> view.LogsOut:
        found = app_logs.read(
            await self.deploys.engine.logs(app.external_id, tail=lines, since=period or "", timestamps=True)
        )
        each = Counter(line.container for line in found if line.container)
        shown = [view.LogLineOut.model_validate(line) for line in found[-lines:]]
        if len(each) == 1:
            # One container: which one it was says nothing.
            for line in shown:
                line.container = ""
        # Docker counts per container, so one that gave all it was asked for has older lines.
        return view.LogsOut(lines=shown, more=len(found) > lines or max(each.values(), default=0) >= lines)

    async def logs_card(self, slug: str, env: str) -> view.LogsCardOut:
        """The newest lines of the main app, for Overview."""
        _, app = await self.find_app(slug, env, None)
        if app is None:
            return view.LogsCardOut(app=None, note="Add an app first. This shows what it writes.")
        if await self._never_ran(app):
            return view.LogsCardOut(app=app.external_id, note="The app hasn't been live yet.")
        try:
            lines = (await self._read_logs(app, None, app_logs.DEFAULT_LINES)).lines
        except DockerEngineError as exc:
            logger.info("console: logs of '%s' not read: %s", app.external_id, exc)
            return view.LogsCardOut(app=app.external_id, note="The server couldn't be asked for the logs just now.")
        return view.LogsCardOut(
            app=app.external_id, note="" if lines else "The app hasn't written anything yet.",
            lines=lines[-LINES_ON_CARD:], checked=len(lines),
            errors=sum(line.level == "error" and not line.follows for line in lines),
        )

    async def variables(self, slug: str, env: str, name: str | None) -> view.VariablesOut:
        app = await self._app(slug, env, name)
        preview = await self._is_preview(app.external_id)
        stack = preview.project if preview else app.external_id
        rows = await self.deploys.list_env_for_tenant(self.session, self.team, stack)
        references = [] if preview else await ServiceReferences(self.session).available(self.team, stack)
        return view.VariablesOut(
            variables=[
                view.VariableOut(
                    key=r.key, value=None if r.is_secret else decrypt(r.value), secret=r.is_secret
                )
                for r in rows
            ],
            read_only=preview is not None,
            references=[view.ReferenceOut(service=r.service, fields=list(r.fields)) for r in references],
        )

    async def _own_variables(self, slug: str, env: str, name: str | None) -> str:
        app = await self._app(slug, env, name)
        if await self._is_preview(app.external_id):
            raise WorkspaceError("A preview uses the variables of its app. Change them there.", 409)
        if await app_origin(self.session, self.team, app.external_id) in ("imported", "template"):
            raise WorkspaceError("The variables of this app can't be changed here yet.", 409)
        return app.external_id

    async def set_variables(
        self, slug: str, env: str, name: str | None, variables: list[Variable]
    ) -> view.VariablesOut:
        """All of them or none."""
        stack = await self._own_variables(slug, env, name)
        for v in variables:
            if not _KEY.fullmatch(v.key) or len(v.key) > 200:
                raise WorkspaceError(
                    f'"{v.key[:60]}" can\'t be a name. Use letters, digits and _, and don\'t start with a digit.',
                    422,
                )
            if "\x00" in v.value:
                raise WorkspaceError(f"The value of {v.key} can't be used.", 422)
        build_time = {
            r.key: r.is_build_time
            for r in await self.session.scalars(
                select(AppEnvVar).where(AppEnvVar.tenant_id == self.team, AppEnvVar.project == stack)
            )
        }
        for v in variables:
            await self.deploys.set_env_for_tenant(
                self.session, self.team, stack, key=v.key, value=v.value, is_secret=v.secret,
                is_build_time=build_time.get(v.key, False),
            )
        if variables:
            self._audit("app.variables.set", stack, ", ".join(v.key for v in variables))
            await self.session.flush()
        return await self.variables(slug, env, name)

    async def delete_variable(
        self, slug: str, env: str, name: str | None, key: str
    ) -> view.VariablesOut:
        stack = await self._own_variables(slug, env, name)
        if not await self.deploys.delete_env_for_tenant(self.session, self.team, stack, key):
            raise WorkspaceError("Variable not found.", 404)
        self._audit("app.variables.remove", stack, key)
        await self.session.flush()
        return await self.variables(slug, env, name)

    def _audit(self, action: str, stack: str, details: str) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=self.team or None,
                actor_email=self.admin.email, action=action, target=f"{self.team}/{stack}",
                details=details[:500],
            )
        )

