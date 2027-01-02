"""What to put right in a project, from what the panel knows already. Nothing is changed here."""

import re
from dataclasses import dataclass, field
from urllib.parse import quote, urlencode

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, Deployment, Environment, WorkspaceApp, WorkspaceProject
from app.models.app_env import AppEnvVar
from app.models.deployment import BUILDER_TEMPLATE
from app.models.team import TEAM_MANAGERS
from app.models.workspace import ENV_PREVIEW, ENV_PRODUCTION, KIND_APP
from app.modules.console.service import ConsoleService
from app.services.app_catalog import refused_templates
from app.services.docker_engine import DockerEngineError
from app.services.secrets import decrypt

_SECRET_NAME = re.compile(
    r"PASSW(OR)?D|PASSPHRASE|SECRET|TOKEN|CREDENTIAL|(API|ACCESS|PRIVATE|ENCRYPTION|MASTER)_?KEY", re.I
)
# Frameworks put these into the pages they send to everybody, so they are no secret.
_FOR_EVERYBODY = re.compile(r"^(NEXT_PUBLIC|NUXT_PUBLIC|VITE|REACT_APP|PUBLIC|EXPO_PUBLIC)_", re.I)
_PASSWORD_IN_ADDRESS = re.compile(r"://[^/\s:@]*:[^/\s@]+@")


@dataclass(frozen=True, slots=True)
class Found:
    name: str
    detail: str = ""
    path: str = ""


@dataclass(frozen=True, slots=True)
class Check:
    id: str
    title: str
    text: str
    state: str
    found: list[Found] = field(default_factory=list)


def _looks_secret(key: str, value: str) -> bool:
    # A reference shows where a value comes from, not the value.
    if not value or "${{" in value or _FOR_EVERYBODY.match(key):
        return False
    return bool(_SECRET_NAME.search(key) or _PASSWORD_IN_ADDRESS.search(value))


class SecurityChecks:
    def __init__(self, console: ConsoleService, session: AsyncSession) -> None:
        self.console = console
        self.session = session
        self.team = console.team
        self._shared: set[str] | DockerEngineError | None = None

    async def run(self, slug: str) -> list[Check]:
        await self.console.refresh_index()
        project = await self.console.find_project(slug)
        checks = [*await self._of_project(project), await self._people()]
        order = {"fix": 0, "unknown": 1, "ok": 2}
        return sorted(checks, key=lambda check: order[check.state])

    async def to_fix(self) -> tuple[list[Check], list[tuple[WorkspaceProject, list[Check]]]]:
        """Of the whole team, and of each project that has something."""
        await self.console.refresh_index()
        projects = (await self.session.scalars(
            select(WorkspaceProject).where(WorkspaceProject.tenant_id == self.team)
            .order_by(WorkspaceProject.name, WorkspaceProject.slug)
        )).all()
        each = [(p, [c for c in await self._of_project(p) if c.state != "ok"]) for p in projects]
        people = await self._people()
        return [people] if people.state != "ok" else [], [(p, checks) for p, checks in each if checks]

    async def _of_project(self, project: WorkspaceProject) -> list[Check]:
        rows = await self.session.execute(
            select(WorkspaceApp, Environment)
            .join(Environment, Environment.id == WorkspaceApp.environment_id)
            .where(Environment.project_id == project.id, WorkspaceApp.kind == KIND_APP)
            .order_by(WorkspaceApp.created_at, WorkspaceApp.name)
        )
        apps = [(app, env) for app, env in rows]
        return [
            await self._templates(project.slug, apps),
            await self._networks(project.slug, apps),
            await self._variables(project.slug, apps),
        ]

    async def _on_shared_network(self) -> set[str]:
        """Of the team's apps. Docker is asked once, for however many projects."""
        if self._shared is None:
            try:
                routed = await self.console.deploys.tools.engine.edge_containers()
            except DockerEngineError as exc:
                self._shared = exc
            else:
                self._shared = {c.stack for c in routed if c.on_shared_network} & await self.console.own_stacks()
        if isinstance(self._shared, DockerEngineError):
            raise self._shared
        return self._shared

    @staticmethod
    def _path(slug: str, tab: str, app: WorkspaceApp, env: Environment) -> str:
        query = "" if env.slug == ENV_PRODUCTION else f"?{urlencode({'env': env.slug})}"
        return f"/projects/{quote(slug)}/apps/{quote(app.external_id)}/{tab}{query}"

    async def _templates(self, slug: str, apps: list[tuple[WorkspaceApp, Environment]]) -> Check:
        """Apps installed before the panel refused such templates (``services/compose_guard.py``)."""
        installed = await self.session.execute(
            select(Deployment.project, Deployment.image).where(
                Deployment.tenant_id == self.team,
                Deployment.builder == BUILDER_TEMPLATE,
                Deployment.project.in_([app.external_id for app, _ in apps]),
            )
        )
        template = {project: slug_ for project, slug_ in installed}
        refused = refused_templates() if template else {}
        found = [
            Found(app.name, f"In its template {refused[template[app.external_id]]}.",
                  self._path(slug, "overview", app, env))
            for app, env in apps
            if template.get(app.external_id) in refused
        ]
        if found:
            return Check(
                "server-access", "An app can reach the server itself",
                "Whoever breaks into it can reach every other app on the server. Remove it, or use another app.",
                "fix", found,
            )
        return Check(
            "server-access", "No app can reach the server itself",
            "Apps have no control over Docker and no folders of the server.", "ok",
        )

    async def _networks(self, slug: str, apps: list[tuple[WorkspaceApp, Environment]]) -> Check:
        try:
            shared = await self._on_shared_network()
        except DockerEngineError:
            return Check(
                "network", "Networks couldn't be checked", "Docker didn't answer. Try again later.", "unknown"
            )
        found = [
            Found(app.name, "", self._path(slug, "deployments", app, env))
            for app, env in apps
            if app.external_id in shared
        ]
        if found:
            return Check(
                "network", "Apps share a network with other apps",
                "Another app on it can open them past the router. Deploy them again to give each a network of "
                "its own. An app from a template has to be installed again.",
                "fix", found,
            )
        return Check(
            "network", "Each app has a network of its own", "Other apps can't open them past the router.", "ok"
        )

    async def _variables(self, slug: str, apps: list[tuple[WorkspaceApp, Environment]]) -> Check:
        # A preview uses those of its app.
        own = {app.external_id: (app, env) for app, env in apps if env.kind != ENV_PREVIEW}
        rows = await self.session.scalars(
            select(AppEnvVar)
            .where(
                AppEnvVar.tenant_id == self.team,
                AppEnvVar.project.in_(list(own)),
                AppEnvVar.is_secret.is_(False),
            )
            .order_by(AppEnvVar.project, AppEnvVar.key)
        )
        found = [
            Found(row.key, f"in {own[row.project][0].name}", self._path(slug, "variables", *own[row.project]))
            for row in rows
            if _looks_secret(row.key, decrypt(row.value))
        ]
        if found:
            return Check(
                "variables", "Passwords and keys that everybody in the team can read",
                "Save them again as a secret. A secret is never shown again.", "fix", found,
            )
        return Check(
            "variables", "Passwords and keys are saved as secrets",
            "Nobody can read them in the panel once they are saved.", "ok",
        )

    async def _people(self) -> Check:
        people = await self.session.scalars(
            select(AdminUser)
            .where(
                AdminUser.tenant_id == self.team,
                AdminUser.is_active.is_(True),
                AdminUser.role.in_(TEAM_MANAGERS),
                AdminUser.totp_enabled.is_(False),
            )
            .order_by(AdminUser.email)
        )
        me = self.console.admin.id
        found = [
            Found(person.email, "you" if person.id == me else "", "/account/profile" if person.id == me else "")
            for person in people
        ]
        if found:
            return Check(
                "people", "People who sign in with only a password",
                "They can change everything here. Each turns on two-factor sign-in in their own profile.",
                "fix", found,
            )
        return Check(
            "people", "Owners and admins sign in with a second step",
            "A stolen password alone doesn't open this project.", "ok",
        )
