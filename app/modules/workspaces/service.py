"""Team → project → environment → app: queries, writes and the index sync.

The hierarchy tables index engine stacks (git deploys, marketplace installs, imports,
previews and managed databases) as services of a ``kind`` (ADR 0019). ``sync`` keeps the index current and is idempotent; it runs before every
listing, so nothing has to remember to call it when a deploy or an import happens.

Placement is owned by the user: a creation path that names an environment records the row
there right away (``place``); otherwise sync only *creates* an app row (in the environment its
source suggests) and refreshes its name and domain. Once a row exists, moving it to
another environment is never undone by a later sync.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.db import session_scope
from app.models import (
    AdminUser,
    AuditEvent,
    Deployment,
    Environment,
    KeptData,
    ManagedDatabase,
    PreviewEnv,
    Tenant,
    TenantResource,
    WorkspaceApp,
    WorkspaceProject,
)
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.models.deployment import BUILDER_TEMPLATE, STATUS_READY
from app.models.team import TEAM_MANAGERS
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.models.workspace import (
    DRIVER_ENGINE,
    ENV_PREVIEW,
    ENV_PRODUCTION,
    ENVIRONMENT_KINDS,
    KIND_APP,
    KIND_DATABASE,
    SERVICE_KINDS,
)
from app.services import kept_data
from app.services.app_turns import is_being_installed
from app.services.backup_schedule import adopt_environment_schedule
from app.services.map_places import forget_places
from app.services.project_links import unlink_gone_projects, unlink_project
from app.services.quota import QuotaService
from app.services.refusals import Refused

# Where sync puts a database that was not created into an environment.
DATABASES_PROJECT = "databases"
# How the environments that sync makes for previews begin.
PREVIEW_SLUG = "preview-"

logger = logging.getLogger(__name__)

WRITE_ROLES = TEAM_MANAGERS


class WorkspaceError(Refused):
    pass


@dataclass(frozen=True)
class StartedProject:
    """A project that was made for its first app."""
    id: str
    slug: str
    environment_id: str


def clean_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > 120 or not name.isprintable():
        raise WorkspaceError("Enter a name of at most 120 characters.", 422)
    return name


async def never_mind(made: StartedProject, *, actor: str) -> None:
    """Its first app was refused, so the project goes too. It stays when something is left in it, as
    when the app couldn't be taken off the server yet. Why the app was refused matters more."""
    async with session_scope() as session:
        project = await session.get(WorkspaceProject, made.id)
        if project is None:
            return
        try:
            await WorkspaceService(session).delete_project(project, actor=actor, never_was=True)
        except WorkspaceError as exc:
            logger.warning("project '%s' stays after its first app was refused: %s", made.slug, exc.message)


def slugify(value: str, *, fallback: str = "default", max_length: int = 63) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:max_length].strip("-")
    return slug or fallback


@dataclass(frozen=True)
class ProjectRow:
    project: WorkspaceProject
    environments: int
    apps: int


@dataclass(frozen=True)
class EnvironmentRow:
    environment: Environment
    apps: int


@dataclass(frozen=True)
class AppRow:
    app: WorkspaceApp
    environment: Environment
    project: WorkspaceProject
    tenant: Tenant
    # The managed database behind a kind=database service.
    database_id: str | None = None


@dataclass(frozen=True)
class TeamCounts:
    projects: int
    environments: int
    apps: int
    members: int


class WorkspaceService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ── Access ────────────────────────────────────────────────────

    async def resolve_team(self, admin: AdminUser, team_ref: str) -> Tenant:
        """The team by slug or id. Anyone but a platform admin only sees their own team;
        another team answers 404 so team slugs cannot be probed."""
        tenant = await self.session.scalar(
            select(Tenant).where((Tenant.slug == team_ref) | (Tenant.id == team_ref))
        )
        if tenant is None or (admin.role != ROLE_PLATFORM_ADMIN and tenant.id != admin.tenant_id):
            raise WorkspaceError("Team not found.", 404)
        return tenant

    async def visible_teams(self, admin: AdminUser) -> list[Tenant]:
        query = select(Tenant).order_by(Tenant.name)
        if admin.role != ROLE_PLATFORM_ADMIN:
            query = query.where(Tenant.id == admin.tenant_id)
        return list((await self.session.scalars(query)).all())

    @staticmethod
    def ensure_can_write(admin: AdminUser) -> None:
        if admin.role not in WRITE_ROLES:
            raise WorkspaceError("Only team owners and admins can change projects.", 403)

    # ── Teams ─────────────────────────────────────────────────────

    async def team_counts(self, tenant_id: str) -> TeamCounts:
        async def count(model, *where) -> int:
            return int(await self.session.scalar(select(func.count()).select_from(model).where(*where)) or 0)

        return TeamCounts(
            projects=await count(WorkspaceProject, WorkspaceProject.tenant_id == tenant_id),
            environments=await count(Environment, Environment.tenant_id == tenant_id),
            apps=await count(WorkspaceApp, WorkspaceApp.tenant_id == tenant_id),
            members=await count(AdminUser, AdminUser.tenant_id == tenant_id),
        )

    # ── Projects ──────────────────────────────────────────────────

    async def list_projects(self, tenant_id: str) -> list[ProjectRow]:
        env_counts = dict(
            (await self.session.execute(
                select(Environment.project_id, func.count())
                .where(Environment.tenant_id == tenant_id)
                .group_by(Environment.project_id)
            )).all()
        )
        app_counts = dict(
            (await self.session.execute(
                select(Environment.project_id, func.count(WorkspaceApp.id))
                .join(WorkspaceApp, WorkspaceApp.environment_id == Environment.id)
                .where(Environment.tenant_id == tenant_id)
                .group_by(Environment.project_id)
            )).all()
        )
        projects = await self.session.scalars(
            select(WorkspaceProject)
            .where(WorkspaceProject.tenant_id == tenant_id)
            .order_by(WorkspaceProject.name)
        )
        return [
            ProjectRow(p, int(env_counts.get(p.id, 0)), int(app_counts.get(p.id, 0)))
            for p in projects.all()
        ]

    async def get_project(self, tenant_id: str, project_ref: str) -> WorkspaceProject:
        project = await self.session.scalar(
            select(WorkspaceProject).where(
                WorkspaceProject.tenant_id == tenant_id,
                (WorkspaceProject.slug == project_ref) | (WorkspaceProject.id == project_ref),
            )
        )
        if project is None:
            raise WorkspaceError("Project not found.", 404)
        return project

    async def create_project(
        self, tenant_id: str, *, name: str, slug: str | None, actor: str
    ) -> WorkspaceProject:
        slug = slugify(slug or name, fallback="project")
        # Also what makes this one transaction on SQLite, where a savepoint alone would be kept.
        await self._my_turn(tenant_id)
        if await self._project_by_slug(tenant_id, slug) is not None:
            raise WorkspaceError(f"A project named '{slug}' already exists.", 409)
        project = WorkspaceProject(tenant_id=tenant_id, slug=slug, name=name.strip())
        await self._add(project, f"A project named '{slug}' already exists.")
        self.session.add(Environment(
            tenant_id=tenant_id, project_id=project.id, slug=ENV_PRODUCTION,
            name="Production", kind=ENV_PRODUCTION,
        ))
        self._audit(actor, "project.create", f"{tenant_id}/{slug}")
        await self.session.flush()
        return project

    async def start_project(self, tenant_id: str, *, name: str, actor: str) -> StartedProject:
        """A project for an app that comes next, which goes into its production. Save it before the
        app is started, and call ``never_mind`` when the app is refused."""
        name = clean_name(name)
        project = await self.create_project(
            tenant_id, name=name, slug=await self._slug_without_letters(tenant_id, name), actor=actor
        )
        production = await self.session.scalar(
            select(Environment.id).where(Environment.project_id == project.id, Environment.slug == ENV_PRODUCTION)
        )
        return StartedProject(project.id, project.slug, production)

    async def _slug_without_letters(self, tenant_id: str, name: str) -> str | None:
        """Addresses have Latin letters and digits only. A name without any gets a number instead
        of being refused because of a word that nobody typed."""
        if slugify(name, fallback=""):
            return None
        taken = set(
            await self.session.scalars(select(WorkspaceProject.slug).where(WorkspaceProject.tenant_id == tenant_id))
        )
        names = ("project" if n == 1 else f"project-{n}" for n in range(1, len(taken) + 2))
        return next(slug for slug in names if slug not in taken)

    async def _add(self, row: WorkspaceProject | Environment, taken: str) -> None:
        """The check for the name can't see what somebody else adds at the same moment. The database can."""
        try:
            async with self.session.begin_nested():
                self.session.add(row)
        except IntegrityError:
            raise WorkspaceError(taken, 409) from None

    async def _my_turn(self, tenant_id: str) -> None:
        """Nobody puts anything into a project, or deletes one, until this is saved."""
        await QuotaService(self.session, tenant_id).wait_turn()

    async def rename_project(self, project: WorkspaceProject, *, name: str, actor: str) -> None:
        if project.name == name.strip():
            return
        project.name = name.strip()
        self._audit(actor, "project.rename", f"{project.tenant_id}/{project.slug}", name)
        await self.session.flush()

    async def delete_project(self, project: WorkspaceProject, *, actor: str, never_was: bool = False) -> None:
        """``never_was``: its first app was refused, so the event of making it goes with it."""
        await self._my_turn(project.tenant_id)
        apps = await self.session.scalar(
            select(func.count(WorkspaceApp.id))
            .join(Environment, WorkspaceApp.environment_id == Environment.id)
            .where(Environment.project_id == project.id)
        )
        if apps:
            raise WorkspaceError("Move or remove the project's apps before deleting it.", 409)
        environments = (await self.session.scalars(
            select(Environment).where(Environment.project_id == project.id)
        )).all()
        # Listed nowhere else, it couldn't be found again.
        if await kept_data.in_environments(self.session, [env.id for env in environments]):
            raise WorkspaceError("Delete the kept data of removed apps in this project first.", 409)
        await forget_places(self.session, [env.id for env in environments])
        await unlink_project(self.session, project.id)
        await self._delete(*environments, project)
        target = f"{project.tenant_id}/{project.slug}"
        if never_was:
            made = await self.session.scalar(
                select(AuditEvent)
                .where(AuditEvent.action == "project.create", AuditEvent.target == target)
                .order_by(AuditEvent.created_at.desc()).limit(1)
            )
            if made is not None:
                await self.session.delete(made)
        else:
            self._audit(actor, "project.delete", target)
        await self.session.flush()

    async def _delete(self, *rows: Environment | WorkspaceProject) -> None:
        """One after the other: what is inside goes first."""
        try:
            async with self.session.begin_nested():
                for row in rows:
                    await self.session.delete(row)
                    await self.session.flush()
        except IntegrityError:  # A listing takes no turn, and may have filed something here just now.
            raise WorkspaceError("Something was put into it just now. Try again.", 409) from None

    # ── Environments ──────────────────────────────────────────────

    async def list_environments(self, project: WorkspaceProject) -> list[EnvironmentRow]:
        counts = dict(
            (await self.session.execute(
                select(WorkspaceApp.environment_id, func.count())
                .join(Environment, WorkspaceApp.environment_id == Environment.id)
                .where(Environment.project_id == project.id)
                .group_by(WorkspaceApp.environment_id)
            )).all()
        )
        envs = await self.session.scalars(
            select(Environment).where(Environment.project_id == project.id)
        )
        order = {kind: i for i, kind in enumerate(ENVIRONMENT_KINDS)}
        rows = [EnvironmentRow(e, int(counts.get(e.id, 0))) for e in envs.all()]
        return sorted(rows, key=lambda r: (order.get(r.environment.kind, 9), r.environment.name))

    async def get_environment(self, project: WorkspaceProject, env_ref: str) -> Environment:
        env = await self.session.scalar(
            select(Environment).where(
                Environment.project_id == project.id,
                (Environment.slug == env_ref) | (Environment.id == env_ref),
            )
        )
        if env is None:
            raise WorkspaceError("Environment not found.", 404)
        return env

    async def create_environment(
        self, project: WorkspaceProject, *, name: str, kind: str, slug: str | None, actor: str
    ) -> Environment:
        if kind not in ENVIRONMENT_KINDS:
            raise WorkspaceError(f"kind must be one of {', '.join(ENVIRONMENT_KINDS)}.", 422)
        slug = slugify(slug or name, fallback=kind)
        await self._my_turn(project.tenant_id)
        await self.get_project(project.tenant_id, project.id)
        if await self._env_by_slug(project.id, slug) is not None:
            raise WorkspaceError(f"An environment named '{slug}' already exists.", 409)
        env = Environment(
            tenant_id=project.tenant_id, project_id=project.id, slug=slug,
            name=name.strip(), kind=kind,
        )
        await self._add(env, f"An environment named '{slug}' already exists.")
        self._audit(actor, "environment.create", f"{project.tenant_id}/{project.slug}/{slug}")
        await self.session.flush()
        return env

    async def delete_environment(self, env: Environment, *, actor: str) -> None:
        await self._my_turn(env.tenant_id)
        apps = await self.session.scalar(
            select(func.count(WorkspaceApp.id)).where(WorkspaceApp.environment_id == env.id)
        )
        if apps:
            raise WorkspaceError("Move the environment's apps before deleting it.", 409)
        if await kept_data.in_environments(self.session, [env.id]):
            raise WorkspaceError("Delete the kept data of removed apps in this environment first.", 409)
        await forget_places(self.session, [env.id])
        await self._delete(env)
        self._audit(actor, "environment.delete", f"{env.tenant_id}/{env.project_id}/{env.slug}")
        await self.session.flush()

    # ── Apps ──────────────────────────────────────────────────────

    async def list_apps(
        self,
        *,
        tenant_id: str | None,
        project_id: str | None = None,
        environment_id: str | None = None,
    ) -> list[AppRow]:
        """Apps with their placement. ``tenant_id=None`` is the platform-wide view and is
        only reachable through a platform-admin route."""
        query = (
            select(WorkspaceApp, Environment, WorkspaceProject, Tenant, ManagedDatabase.id)
            .join(Environment, WorkspaceApp.environment_id == Environment.id)
            .join(WorkspaceProject, Environment.project_id == WorkspaceProject.id)
            .join(Tenant, WorkspaceApp.tenant_id == Tenant.id)
            .outerjoin(
                ManagedDatabase,
                (ManagedDatabase.project == WorkspaceApp.external_id)
                & (WorkspaceApp.kind == KIND_DATABASE),
            )
            .order_by(Tenant.name, WorkspaceProject.name, Environment.name, WorkspaceApp.name)
        )
        if tenant_id is not None:
            query = query.where(WorkspaceApp.tenant_id == tenant_id)
        if project_id is not None:
            query = query.where(Environment.project_id == project_id)
        if environment_id is not None:
            query = query.where(WorkspaceApp.environment_id == environment_id)
        return [AppRow(*row) for row in (await self.session.execute(query)).all()]

    async def move_app(
        self, tenant_id: str, app_id: str, *, environment_id: str, actor: str
    ) -> WorkspaceApp:
        app = await self.session.scalar(
            select(WorkspaceApp).where(WorkspaceApp.id == app_id, WorkspaceApp.tenant_id == tenant_id)
        )
        if app is None:
            raise WorkspaceError("App not found.", 404)
        await self._my_turn(tenant_id)
        env = await self.require_environment(tenant_id, environment_id)
        app.environment_id = env.id
        if app.kind == KIND_DATABASE:
            db = await self.session.scalar(
                select(ManagedDatabase).where(
                    ManagedDatabase.project == app.external_id,
                    ManagedDatabase.tenant_id == tenant_id,
                )
            )
            if db is not None:
                db.environment_id = env.id
                await adopt_environment_schedule(self.session, db)
        self._audit(actor, "app.move", f"{tenant_id}/{app.name}", env.id)
        await self.session.flush()
        for preview in await self.session.scalars(
            select(PreviewEnv).where(
                PreviewEnv.tenant_id == tenant_id, PreviewEnv.project == app.external_id
            )
        ):
            await self._file_preview(preview)
        await self._drop_empty_previews()
        return app

    # ── Placement at creation ─────────────────────────────────────

    async def require_environment(self, tenant_id: str | None, environment_id: str) -> Environment:
        """The environment a new service goes into; another team's answers 404."""
        env = await self.session.scalar(
            select(Environment).where(
                Environment.id == environment_id, Environment.tenant_id == (tenant_id or "")
            )
        )
        if env is None:
            raise WorkspaceError("Environment not found.", 404)
        return env

    async def place(
        self,
        env: Environment,
        external_id: str,
        *,
        kind: str,
        name: str,
        domain: str = "",
    ) -> WorkspaceApp:
        """Record a just-created service in ``env``. Called by the creation paths; later
        syncs keep it there."""
        if kind not in SERVICE_KINDS:
            raise WorkspaceError(f"kind must be one of {', '.join(SERVICE_KINDS)}.", 422)
        await self._my_turn(env.tenant_id)
        await self.require_environment(env.tenant_id, env.id)  # It may have been deleted since it was chosen.
        app = await self._app(env.tenant_id, DRIVER_ENGINE, external_id)
        if app is None:
            app = WorkspaceApp(
                tenant_id=env.tenant_id, environment_id=env.id, driver=DRIVER_ENGINE,
                external_id=external_id, kind=kind, name=name, domain=domain or "",
            )
            self.session.add(app)
        else:
            app.environment_id = env.id
            app.kind = kind
            app.name = name or app.name
        await self.session.flush()
        return app

    # ── Index sync ────────────────────────────────────────────────

    async def refresh(self) -> None:
        """``sync``, for whoever is about to read the index: what somebody else changes at the same moment is no
        error. They have written the rows, or the next refresh does."""
        try:
            async with self.session.begin_nested():
                await self.sync()
        except (IntegrityError, StaleDataError):
            logger.info("the index was changed by another request at the same time")
        except OperationalError as exc:
            # SQLite refuses a second writer ("database is locked").
            if "locked" not in str(exc).lower():
                raise
            logger.info("the index isn't refreshed: another request is writing")

    async def sync(self) -> None:
        """Index engine workloads: every git deploy, marketplace install and import
        (``TenantResource`` docker/app or a ``Deployment``), plus preview stacks. Rows for
        stacks that no longer exist are pruned; where a row sits is the user's choice and
        is never changed here."""
        if self.session.get_bind().dialect.name == "postgresql":
            # One at a time, until the caller's transaction ends.
            await self.session.execute(text("SELECT pg_advisory_xact_lock(hashtext('tetra-index'))"))
        # Read before everything else: what is put somewhere from now on isn't in it, so it isn't taken for a leftover.
        indexed = (
            await self.session.execute(
                select(WorkspaceApp.id, WorkspaceApp.tenant_id, WorkspaceApp.external_id)
            )
        ).all()
        previews = (await self.session.scalars(select(PreviewEnv))).all()
        preview_stacks = {(p.tenant_id, p.preview_project) for p in previews}

        latest: dict[tuple[str, str], str] = {}
        resources = await self.session.execute(
            select(TenantResource.tenant_id, TenantResource.external_id).where(
                TenantResource.provider == PROVIDER_DOCKER,
                TenantResource.resource_type == RESOURCE_TYPE_APP,
            )
        )
        for tenant_id, stack in resources.all():
            latest.setdefault((tenant_id, stack), "")
        rows = (
            await self.session.execute(
                select(
                    Deployment.tenant_id, Deployment.project, Deployment.domain, Deployment.status, Deployment.builder
                )
                .where(Deployment.removed_at.is_(None))
                .order_by(Deployment.created_at)
            )
        ).all()
        # An app that was live once but has no app record any more was removed. One without
        # either is new: its first deployment is running or failed, and can be tried again.
        removed = {
            (row.tenant_id, row.project) for row in rows if row.status == STATUS_READY
        } - latest.keys()
        # Nothing is left of an app from the marketplace that couldn't be installed. It stays where somebody
        # put it, but gets no project.
        not_installed = {
            (row.tenant_id, row.project) for row in rows if row.builder == BUILDER_TEMPLATE
        } - removed - latest.keys()
        for tenant_id, stack, domain, *_ in rows:
            key = (tenant_id, stack)
            if key not in removed:
                latest[key] = domain or latest.get(key, "")

        known = {(row.tenant_id, row.external_id) for row in indexed}
        live: set[tuple[str, str]] = set()
        for (tenant_id, stack), domain in latest.items():
            if (tenant_id, stack) in preview_stacks:
                continue
            live.add((tenant_id, stack))
            app = await self._app(tenant_id, DRIVER_ENGINE, stack)
            if app is not None:
                app.name, app.domain, app.kind = stack, domain or app.domain, KIND_APP
                continue
            if (tenant_id, stack) in known or (tenant_id, stack) in not_installed or is_being_installed(stack):
                continue  # Removed since the first question, or not there yet: its project would stay.
            # Nobody has put it anywhere yet, so it gets a project of its own.
            project = await self._ensure_project(tenant_id, stack, stack)
            env = await self._ensure_env(project, ENV_PRODUCTION, "Production", ENV_PRODUCTION)
            await self._upsert_app(tenant_id, DRIVER_ENGINE, stack, env=env, name=stack, domain=domain)

        for preview in previews:
            live.add((preview.tenant_id, preview.preview_project))
            parent = (preview.tenant_id, preview.project)
            if parent in known and await self._app(preview.tenant_id, DRIVER_ENGINE, preview.project) is None:
                continue  # Removed since the first question, and the preview with it.
            await self._file_preview(preview)

        databases = (await self.session.scalars(select(ManagedDatabase))).all()
        env_ids = {db.environment_id for db in databases if db.environment_id}
        envs = {
            e.id: e for e in (await self.session.scalars(
                select(Environment).where(Environment.id.in_(env_ids))
            )).all()
        } if env_ids else {}
        for db in databases:
            live.add((db.tenant_id, db.project))
            env = envs.get(db.environment_id or "")
            if env is None or env.tenant_id != db.tenant_id:
                if is_being_installed(db.project):
                    continue
                project = await self._ensure_project(db.tenant_id, DATABASES_PROJECT, "Databases")
                env = await self._ensure_env(project, ENV_PRODUCTION, "Production", ENV_PRODUCTION)
                # Filed here, it belongs here: its backup schedule is this environment's.
                db.environment_id = env.id
            await self._upsert_app(
                db.tenant_id, DRIVER_ENGINE, db.project, env=env, name=db.name, domain="",
                kind=KIND_DATABASE,
            )

        # A removed app (or a rolled-back import) leaves no stack behind: drop its row.
        await self.session.flush()
        gone = [row.id for row in indexed if (row.tenant_id, row.external_id) not in live]
        for start in range(0, len(gone), 500):  # SQLite takes no more than 999 values at once.
            await self.session.execute(
                delete(WorkspaceApp).where(WorkspaceApp.id.in_(gone[start:start + 500]))
            )
        await self._drop_empty_previews()
        await unlink_gone_projects(self.session)

    async def _file_preview(self, preview: PreviewEnv) -> None:
        """A preview belongs to its app: it goes where the app goes."""
        project = await self._project_of(preview.tenant_id, preview.project)
        env = await self._ensure_env(
            project, slugify(f"{PREVIEW_SLUG}{preview.branch}"), preview.branch, ENV_PREVIEW
        )
        app = await self._upsert_app(
            preview.tenant_id, DRIVER_ENGINE, preview.preview_project,
            env=env, name=preview.preview_project, domain=preview.domain,
        )
        app.environment_id = env.id

    async def _drop_empty_previews(self) -> None:
        """The environments that sync made for branches that no longer have a preview. One that
        holds the data of a removed app stays, or nobody could find that data again."""
        for env in await self.session.scalars(
            select(Environment).where(
                Environment.kind == ENV_PREVIEW,
                Environment.slug.startswith(PREVIEW_SLUG, autoescape=True),
                Environment.id.not_in(select(WorkspaceApp.environment_id)),
                Environment.id.not_in(select(KeptData.environment_id)),
            )
        ):
            await forget_places(self.session, [env.id])
            await self.session.delete(env)
        await self.session.flush()

    async def _project_of(self, tenant_id: str, stack: str) -> WorkspaceProject:
        """The project that the app ``stack`` is in."""
        project = await self.session.scalar(
            select(WorkspaceProject)
            .join(Environment, Environment.project_id == WorkspaceProject.id)
            .join(WorkspaceApp, WorkspaceApp.environment_id == Environment.id)
            .where(WorkspaceApp.tenant_id == tenant_id, WorkspaceApp.external_id == stack)
        )
        return project or await self._ensure_project(tenant_id, stack, stack)

    # ── Helpers ───────────────────────────────────────────────────

    async def _project_by_slug(self, tenant_id: str, slug: str) -> WorkspaceProject | None:
        return await self.session.scalar(
            select(WorkspaceProject).where(
                WorkspaceProject.tenant_id == tenant_id, WorkspaceProject.slug == slug
            )
        )

    async def _env_by_slug(self, project_id: str, slug: str) -> Environment | None:
        return await self.session.scalar(
            select(Environment).where(Environment.project_id == project_id, Environment.slug == slug)
        )

    async def _app(self, tenant_id: str, driver: str, external_id: str) -> WorkspaceApp | None:
        return await self.session.scalar(
            select(WorkspaceApp).where(
                WorkspaceApp.tenant_id == tenant_id,
                WorkspaceApp.driver == driver,
                WorkspaceApp.external_id == external_id,
            )
        )

    async def _ensure_project(self, tenant_id: str, slug: str, name: str) -> WorkspaceProject:
        slug = slugify(slug, fallback="project")
        project = await self._project_by_slug(tenant_id, slug)
        if project is None:
            project = WorkspaceProject(tenant_id=tenant_id, slug=slug, name=name)
            self.session.add(project)
            await self.session.flush()
        return project

    async def _ensure_env(
        self, project: WorkspaceProject, slug: str, name: str, kind: str
    ) -> Environment:
        env = await self._env_by_slug(project.id, slug)
        if env is None:
            env = Environment(
                tenant_id=project.tenant_id, project_id=project.id, slug=slug, name=name, kind=kind
            )
            self.session.add(env)
            await self.session.flush()
        return env

    async def _upsert_app(
        self,
        tenant_id: str,
        driver: str,
        external_id: str,
        *,
        env: Environment,
        name: str,
        domain: str,
        kind: str = KIND_APP,
    ) -> WorkspaceApp:
        app = await self._app(tenant_id, driver, external_id)
        if app is None:
            app = WorkspaceApp(
                tenant_id=tenant_id, environment_id=env.id, driver=driver,
                external_id=external_id, kind=kind, name=name, domain=domain or "",
            )
            self.session.add(app)
            await self.session.flush()
        else:
            app.name = name or app.name
            app.domain = domain or app.domain
            app.kind = kind
        return app

    def _audit(self, actor: str, action: str, target: str, details: str = "") -> None:
        # Every target starts with the team it changed, which may not be the actor's own.
        team = target.split("/", 1)[0] or None
        self.session.add(
            AuditEvent(tenant_id=team, actor_email=actor, action=action, target=target, details=details)
        )
