"""The settings of an app from Git: where its code is, how it is built, how it is checked."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, AppSettings, DeployHook, Deployment
from app.models.deployment import KIND_DEPLOYMENT
from app.models.team import TEAM_MANAGERS
from app.modules.deploys.records import live_version
from app.services.audit import record
from app.services.builder import BuildOptions, is_git_address
from app.services.code_hosts import host_of, source_changed
from app.services.docker_engine import DockerEngineError
from app.services.health import DEFAULT_SECONDS

DEFAULT_PORT = 3000
MAX_SECONDS = 600
# They decide what of a repository can be read on the app's page.
_WHAT_IS_TAKEN = {"repository", "branch", "folder", "build_command", "start_command"}

_SCP_STYLE = re.compile(r"^[\w.-]+@[\w.-]+:[\w./~-]+$")
_BAD_IN_BRANCH = re.compile(r"[\s~^:?*\[\\\x00-\x1f]|\.\.|@\{|//")


@dataclass(frozen=True, slots=True)
class AppConfig:
    repository: str = ""
    branch: str = "main"
    folder: str = ""
    build_command: str = ""
    start_command: str = ""
    health_path: str = ""
    health_seconds: int = DEFAULT_SECONDS

    @property
    def build(self) -> BuildOptions:
        return BuildOptions(self.folder, self.build_command, self.start_command)


def _refuse(message: str) -> DockerEngineError:
    return DockerEngineError(message=message, code=422)


def require_git_address(git_url: str) -> None:
    if not is_git_address(git_url) or len(git_url) > 500:
        raise DockerEngineError(
            message="Enter the address of the repository, such as https://github.com/acme/shop.",
            code=422,
        )


def clean_repository(value: str) -> str:
    """The address as Git takes it. ``github.com/a/b`` is short for ``https://github.com/a/b``."""
    value = value.strip()
    problem = "Enter the address of the repository, such as github.com/acme/shop."
    if _SCP_STYLE.match(value):
        return value
    if "://" not in value:
        value = f"https://{value}"
    try:
        parts = urlsplit(value)
        host = parts.hostname
    except ValueError as exc:
        raise _refuse(problem) from exc
    if parts.scheme not in {"https", "http", "ssh"} or not host or "." not in host and host != "localhost":
        raise _refuse(problem)
    if len(value) > 500 or not parts.path.strip("/") or re.search(r"[\s\x00-\x1f]", value):
        raise _refuse(problem)
    if parts.password or (parts.username and parts.scheme != "ssh"):
        raise _refuse("Leave the user name and password out of the repository address.")
    return value


def without_password(repository: str) -> str:
    """An address saved before passwords were refused, safe to show."""
    if _SCP_STYLE.match(repository) or "@" not in repository:
        return repository
    parts = urlsplit(repository)
    return urlunsplit(parts._replace(netloc=parts.netloc.rsplit("@", 1)[-1]))


def clean_setting(name: str, value: str | int) -> str | int:
    if name == "health_seconds":
        try:
            seconds = int(value)
        except (TypeError, ValueError):
            seconds = 0
        if not 1 <= seconds <= MAX_SECONDS:
            raise _refuse(f"Enter a whole number of seconds from 1 to {MAX_SECONDS}.")
        return seconds
    text = str(value).strip()
    if name == "repository":
        return clean_repository(text)
    if name == "branch":
        if not text or text.startswith("-") or len(text) > 120 or _BAD_IN_BRANCH.search(text):
            raise _refuse("Enter the name of a branch, such as main.")
        return text
    if name == "folder":
        parts = [p for p in text.split("/") if p not in ("", ".")]
        if ".." in parts or "\\" in text or len(text) > 255 or not text.isprintable():
            raise _refuse("Enter a folder inside the repository, such as apps/web.")
        return "/".join(parts)
    if name == "health_path":
        if text and (not text.startswith("/") or len(text) > 255 or re.search(r"[\s\x00-\x1f#]", text)):
            raise _refuse("Start the page address with a slash, such as /health.")
        return text
    if len(text) > 500 or (text and not text.isprintable()):
        raise _refuse("Write the command on one line of at most 500 characters.")
    return text


class AppSettingsService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, tenant_id: str | None, project: str) -> AppConfig:
        row = await self._row(tenant_id, project)
        saved = {name: getattr(row, name) for name in AppConfig.__slots__} if row else {}
        if not saved.get("repository") or not saved.get("branch"):
            repository, branch = await self._source(tenant_id, project)
            saved["repository"] = saved.get("repository") or repository
            saved["branch"] = saved.get("branch") or branch
        return AppConfig(**saved)

    async def update(
        self, tenant_id: str | None, project: str, changes: dict[str, str | int], *, by: AdminUser
    ) -> AppConfig:
        before = await self.get(tenant_id, project)
        cleaned = {name: clean_setting(name, value) for name, value in changes.items()}
        if by.role not in TEAM_MANAGERS and _WHAT_IS_TAKEN & cleaned.keys() and await host_of(self.session, tenant_id, project):
            raise DockerEngineError(
                message="Only owners and admins can change how an app from a connected repository is built.", code=403
            )
        row = await self._row(tenant_id, project)
        if row is None:
            row = AppSettings(tenant_id=tenant_id or "", project=project)
            self.session.add(row)
        for name, value in cleaned.items():
            setattr(row, name, value)
        await self.session.flush()
        config = await self.get(tenant_id, project)
        if {"repository", "branch"} & cleaned.keys():
            await self._move_hooks(tenant_id, project, config)
            await source_changed(self.session, tenant_id, project, config.repository, config.branch)
        if changed := [name for name in sorted(cleaned) if getattr(before, name) != getattr(config, name)]:
            record(self.session, by, "app.settings", project, ", ".join(changed))
        return config

    async def keep_source(self, tenant_id: str | None, project: str) -> AppConfig:
        """Save the repository and branch the app deploys from now, before the hooks or versions
        they are read from change. What is saved already stays."""
        config = await self.get(tenant_id, project)
        row = await self._row(tenant_id, project)
        if row is None:
            row = AppSettings(tenant_id=tenant_id or "", project=project)
            self.session.add(row)
        row.repository = row.repository or config.repository
        row.branch = row.branch or config.branch
        await self.session.flush()
        return config

    async def port(self, tenant_id: str | None, project: str) -> int:
        """The port of the newest version that says one."""
        port = await self.session.scalar(
            select(Deployment.port)
            .where(
                Deployment.tenant_id == (tenant_id or ""),
                Deployment.project == project,
                Deployment.removed_at.is_(None),
                Deployment.port > 0,
            )
            .order_by(Deployment.created_at.desc())
            .limit(1)
        )
        return port or DEFAULT_PORT

    async def live_port(self, tenant_id: str | None, project: str) -> int:
        """The port of the version that is live, 0 if none is."""
        live = await live_version(self.session, tenant_id, project)
        return live.port if live else 0

    async def _row(self, tenant_id: str | None, project: str) -> AppSettings | None:
        return await self.session.scalar(
            select(AppSettings).where(
                AppSettings.tenant_id == (tenant_id or ""), AppSettings.project == project
            )
        )

    async def _source(self, tenant_id: str | None, project: str) -> tuple[str, str]:
        """For an app nobody changed the Git settings of: what its push hook says, else what it
        was first deployed from."""
        team = tenant_id or ""
        hook = await self.session.scalar(
            select(DeployHook)
            .where(DeployHook.tenant_id == team, DeployHook.project == project, DeployHook.git_url != "")
            .order_by(DeployHook.created_at.desc())
            .limit(1)
        )
        if hook is not None:
            return hook.git_url, hook.ref
        first = await self.session.scalar(
            select(Deployment)
            .where(
                Deployment.tenant_id == team, Deployment.project == project,
                Deployment.git_url != "", Deployment.kind == KIND_DEPLOYMENT,
                Deployment.removed_at.is_(None),
            )
            .order_by(Deployment.created_at)
            .limit(1)
        )
        return (first.git_url, first.ref) if first is not None else ("", "main")

    async def _move_hooks(self, tenant_id: str | None, project: str, config: AppConfig) -> None:
        """A push to the new branch is what deploys from now on."""
        for hook in await self.session.scalars(
            select(DeployHook).where(
                DeployHook.tenant_id == (tenant_id or ""), DeployHook.project == project
            )
        ):
            hook.git_url, hook.ref = config.repository, config.branch


def shown(config: AppConfig) -> dict[str, str | int]:
    return {**asdict(config), "repository": without_password(config.repository)}
