"""One app of a project, as its page in the console shows it: settings, pushes, logs and variables."""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select

from app.models import (
    AppEnvVar,
    AuditEvent,
    DeployHook,
    WorkspaceApp,
)
from app.modules.console import view
from app.modules.console.service import ConsoleService
from app.modules.deploys.app_settings import (
    AppConfig,
    AppSettingsService,
    shown,
)
from app.modules.deploys.hooks import DeployHooks
from app.modules.deploys.variables import AppVariables
from app.modules.deploys.variables_seen import waiting
from app.modules.workspaces.references import ServiceReferences
from app.modules.workspaces.service import WorkspaceError, WorkspaceService
from app.services import app_logs
from app.services.app_origin import app_origin
from app.services.docker_engine import DockerEngineError
from app.services.github_webhook import hook_url
from app.services.secrets import decrypt

logger = logging.getLogger(__name__)

LINES_ON_CARD = 5

_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# What each settings section holds: the name in the console, and the name in ``AppConfig``.
SECTIONS: dict[str, dict[str, str]] = {
    "git": {"repository": "repository", "branch": "branch"},
    "build": {"folder": "folder", "build": "build_command", "start": "start_command"},
    "health-check": {"path": "health_path", "seconds": "health_seconds"},
}


@dataclass(frozen=True, slots=True)
class Variable:
    key: str
    value: str
    secret: bool


class AppPage:
    """``name`` is the app's own, and without it the main app of the environment is meant."""

    def __init__(self, console: ConsoleService, slug: str, env: str, name: str | None = None) -> None:
        self.console, self.slug, self.env, self.name = console, slug, env, name
        self.session, self.team = console.session, console.team

    async def _app(self) -> WorkspaceApp:
        return await self.console.app_of(self.slug, self.env, self.name)

    async def settings(
        self, section: str, changes: dict[str, str]
    ) -> dict[str, str]:
        """One section, after changing what is given."""
        fields = SECTIONS.get(section)
        app = await self._app()
        stack = app.external_id
        if fields is None or await app_origin(self.session, self.team, stack) != "git":
            raise WorkspaceError("These settings don't exist for this project.", 404)
        settings = AppSettingsService(self.session)
        if preview := await self.console.preview_of(stack):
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

    async def turn_on_pushes(
        self, previews: bool
    ) -> tuple[dict[str, str], str]:
        """A new webhook for the app's branch, in place of any it had. The secret is shown once."""
        stack = await self._git_app()
        settings = AppSettingsService(self.session)
        # Before the old hooks go: an app nobody set up reads its branch from them.
        config = await settings.keep_source(self.team, stack)
        for hook in await self._hooks(stack):
            await self.session.delete(hook)
        hook, secret = await DeployHooks(self.session, self.team).create(
            stack, git_url=config.repository, ref=config.branch,
            port=await settings.port(self.team, stack), previews=previews,
        )
        self._audit("app.pushes.on", stack, "previews" if previews else "branch only")
        await self.session.commit()
        return await self._pushes(stack), secret

    async def turn_off_pushes(self) -> dict[str, str]:
        stack = await self._git_app()
        await AppSettingsService(self.session).keep_source(self.team, stack)
        for hook in await self._hooks(stack):
            await self.session.delete(hook)
        self._audit("app.pushes.off", stack, "")
        await self.session.commit()
        return await self.settings("git", {})

    async def _git_app(self) -> str:
        """The stack of an app from Git that may take pushes: not a preview."""
        WorkspaceService.ensure_can_write(self.console.admin)
        stack = (await self._app()).external_id
        if await app_origin(self.session, self.team, stack) != "git":
            raise WorkspaceError("Only an app from Git can be deployed on a push.", 404)
        if await self.console.preview_of(stack):
            raise WorkspaceError("A preview follows its app. Change this in the app it was made from.", 409)
        return stack

    async def _pushes(self, stack: str) -> dict[str, str]:
        """What a push does (nothing, deploy, or also preview other branches), and where GitHub sends it."""
        hooks = [h for h in await self._hooks(stack) if h.enabled]
        return {
            "pushes": "previews" if any(h.previews for h in hooks) else "yes" if hooks else "no",
            "pushUrl": hook_url(hooks[-1].id) if hooks else "",
        }

    async def _hooks(self, stack: str) -> list[DeployHook]:
        return list(
            await self.session.scalars(
                select(DeployHook)
                .where(DeployHook.tenant_id == self.team, DeployHook.project == stack)
                .order_by(DeployHook.created_at)
            )
        )

    async def logs(
        self, *,
        period: app_logs.Period | None = None, lines: int = app_logs.DEFAULT_LINES,
    ) -> view.LogsOut:
        return await self._read_logs(await self._app(), period, lines)

    async def logs_card(self) -> view.LogsCardOut:
        """The newest lines of the main app, for Overview."""
        _, app = await self.console.find_app(self.slug, self.env, None)
        if app is None:
            return view.LogsCardOut(app=None, note="Add an app first. This shows what it writes.")
        if await self.console.never_ran(app):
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

    async def _read_logs(self, app: WorkspaceApp, period: str | None, lines: int) -> view.LogsOut:
        if app.external_id not in await self.console.own_stacks():
            return view.LogsOut(lines=[], more=False)  # Another team's app may have the name by now.
        found = app_logs.read(
            await self.console.deploys.tools.engine.logs(app.external_id, tail=lines, since=period or "", timestamps=True)
        )
        each = Counter(line.container for line in found if line.container)
        shown = [view.LogLineOut.model_validate(line) for line in found[-lines:]]
        if len(each) == 1:
            # One container: which one it was says nothing.
            for line in shown:
                line.container = ""
        # Docker counts per container, so one that gave all it was asked for has older lines.
        return view.LogsOut(lines=shown, more=len(found) > lines or max(each.values(), default=0) >= lines)

    async def variables(self) -> view.VariablesOut:
        app = await self._app()
        preview = await self.console.preview_of(app.external_id)
        stack = preview.project if preview else app.external_id
        rows = await AppVariables(self.session, self.team, stack).all()
        found = await waiting(self.session, self.team, app.external_id)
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
            waiting=found.changes, applies=found.applies, unreadable=found.unreadable,
        )

    async def set_variables(
        self, variables: list[Variable]
    ) -> view.VariablesOut:
        """All of them or none."""
        stack = await self._own_variables()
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
            await AppVariables(self.session, self.team, stack).set(
                v.key, v.value, is_secret=v.secret, is_build_time=build_time.get(v.key, False)
            )
        if variables:
            self._audit("app.variables.set", stack, ", ".join(v.key for v in variables))
            await self.session.flush()
        return await self.variables()

    async def delete_variable(
        self, key: str
    ) -> view.VariablesOut:
        stack = await self._own_variables()
        if not await AppVariables(self.session, self.team, stack).delete(key):
            raise WorkspaceError("Variable not found.", 404)
        self._audit("app.variables.remove", stack, key)
        await self.session.flush()
        return await self.variables()

    async def _own_variables(self) -> str:
        app = await self._app()
        if await self.console.preview_of(app.external_id):
            raise WorkspaceError("A preview uses the variables of its app. Change them there.", 409)
        if await app_origin(self.session, self.team, app.external_id) in ("imported", "template"):
            raise WorkspaceError("The variables of this app can't be changed here yet.", 409)
        return app.external_id

    def _audit(self, action: str, stack: str, details: str) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=self.team or None,
                actor_email=self.console.admin.email, action=action, target=f"{self.team}/{stack}",
                details=details[:500],
            )
        )
