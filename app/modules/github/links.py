"""Which app is made from which repository, and the way in for every build of it."""

import asyncio
from dataclasses import dataclass

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import DeployHook, WorkspaceApp
from app.models.github import GitHubAppSetup, GitHubConnection, GitHubLink, GitHubRepository
from app.modules.console.service import ConsoleService
from app.modules.console.view import AppAddedOut
from app.modules.deploys.app_settings import AppSettingsService, clean_setting
from app.modules.github.connecting import is_fresh
from app.modules.github.schemas import AppGitHubOut, AppIn, CanLinkOut
from app.modules.github.setup import back_to_addresses, client_of, must_be_set_up, the_app
from app.services.app_origin import app_origin
from app.services.audit import record
from app.services.builder import BuildError
from app.services.code_hosts import WayIn
from app.services.github_app import WEB, GitHubApp, GitHubProblem, NotNow, SetupBroken
from app.services.github_webhook import hook_url
from app.services.plugin_state import PluginStateService
from app.services.quota import QuotaService
from app.services.refusals import Refused
from app.services.repository import repository_of

OFF = "The GitHub plugin is switched off, and this app's code is read through it."
NOT_SET_UP = "GitHub isn't set up on this panel any more. A platform admin has to do that again."
NO_ACCESS = "Your team no longer has access to this repository at GitHub. Connect GitHub again in Settings."
PAUSED = "The panel's access is paused at GitHub. The owner of the account can let it go on there."
NOT_YOURS = "Your team has no such repository. Connect GitHub again to refresh the list."
OLD = "The list of repositories is more than a week old. Connect GitHub again to refresh it."
NO_BRANCH = "The repository has no branch with this name."
# Seconds before GitHub is asked again when it stumbled.
WAITS = (2, 6)


@dataclass(frozen=True, slots=True)
class Access:
    """What a team may read of an app's repository, or why nothing."""

    setup: GitHubAppSetup | None = None
    proof: GitHubRepository | None = None
    problem: str = ""


async def proof_of(session: AsyncSession, team: str, repository_id: int) -> tuple[GitHubRepository, bool] | None:
    """The team's own proof for a repository, and whether its account is paused."""
    found = (await session.execute(
        select(GitHubRepository, GitHubConnection.suspended).join(
            GitHubConnection, (GitHubConnection.tenant_id == GitHubRepository.tenant_id)
            & (GitHubConnection.installation_id == GitHubRepository.installation_id),
        ).where(GitHubRepository.tenant_id == team, GitHubRepository.repository_id == repository_id)
    )).first()
    return (found[0], found[1]) if found else None


async def access_of(session: AsyncSession, link: GitHubLink) -> Access:
    """The only place that answers whether an app's code may be read now."""
    if not await PluginStateService(session, get_settings()).is_on("github", link.tenant_id):
        return Access(problem=OFF)
    row = await the_app(session)
    if row is None:
        return Access(problem=NOT_SET_UP)
    found = await proof_of(session, link.tenant_id, link.repository_id)
    if found is None:
        return Access(problem=NO_ACCESS)
    return Access(problem=PAUSED) if found[1] else Access(row, found[0])


async def link_of(session: AsyncSession, team: str, app: str) -> GitHubLink | None:
    return await session.scalar(
        select(GitHubLink).where(GitHubLink.tenant_id == team, GitHubLink.project == app)
    )


async def mark_broken(broken: bool) -> None:
    async with session_scope() as session:
        await session.execute(
            update(GitHubAppSetup).where(GitHubAppSetup.broken.is_not(broken)).values(broken=broken)
            .execution_options(synchronize_session=False)
        )


class GitHubHost:
    """What the core asks (``app/services/code_hosts.py``)."""

    async def uses(self, session: AsyncSession, tenant_id: str, app: str) -> bool:
        return await link_of(session, tenant_id, app) is not None

    async def way_in(self, tenant_id: str, app: str) -> WayIn:
        async with session_scope() as session:
            link = await link_of(session, tenant_id, app)
            access = await access_of(session, link) if link else Access(problem=NO_ACCESS)
        if access.setup is None or access.proof is None:
            raise BuildError(message=access.problem, code=409)
        try:
            token, name = await _token(client_of(access.setup), access.proof)
        except GitHubProblem as exc:
            if isinstance(exc, SetupBroken):
                await mark_broken(True)
            raise BuildError(message=exc.message, code=exc.status_code) from None
        return WayIn(f"{WEB}/{name}", token)

    async def source_changed(
        self, session: AsyncSession, tenant_id: str, app: str, repository: str, branch: str
    ) -> None:
        """Another repository that the team connected too is taken over. Any other ends the link: the
        app is then read as it would be without GitHub."""
        link = await link_of(session, tenant_id, app)
        if link is None:
            return
        link.head_seen, link.carried_by, link.tried_again, link.note = "", "", False, ""
        known = await proof_of(session, tenant_id, link.repository_id)
        wanted = _name_in(repository)
        # It may be called otherwise now than in the app's settings.
        if wanted and wanted in {link.full_name.lower(), known[0].full_name.lower() if known else ""}:
            return
        other = await _proof_named(session, tenant_id, wanted)
        if other is None:
            await session.delete(link)
        else:
            # The same rule as for a new app, or an old proof would open code that they lost long ago.
            other = await _may_be_linked(session, tenant_id, other.repository_id)
            link.repository_id, link.full_name = other.repository_id, other.full_name
        await session.flush()

    async def app_gone(self, session: AsyncSession, tenant_id: str, app: str) -> None:
        await session.execute(
            delete(GitHubLink).where(GitHubLink.tenant_id == tenant_id, GitHubLink.project == app)
            .execution_options(synchronize_session=False)
        )


async def _token(client: GitHubApp, proof: GitHubRepository) -> tuple[str, str]:
    """Asked again when GitHub stumbles: nobody is there to press Deploy after a push."""
    for wait in WAITS:
        try:
            return await client.token(proof.installation_id, proof.repository_id)
        except NotNow:
            await asyncio.sleep(wait)
    return await client.token(proof.installation_id, proof.repository_id)


def _name_in(address: str) -> str:
    """owner/name, for an address at GitHub."""
    found = repository_of(address)
    return found.path.removesuffix(".git") if found and found.host == "github.com" else ""


async def _proof_named(session: AsyncSession, team: str, name: str) -> GitHubRepository | None:
    if not name:
        return None
    return await session.scalar(
        select(GitHubRepository).where(
            GitHubRepository.tenant_id == team, func.lower(GitHubRepository.full_name) == name.lower()
        ).order_by(GitHubRepository.proven_at.desc()).limit(1)
    )


async def _may_be_linked(session: AsyncSession, team: str, repository_id: int) -> GitHubRepository:
    found = await proof_of(session, team, repository_id)
    if found is None:
        raise Refused(NOT_YOURS, 404)
    proof, paused = found
    if paused:
        raise Refused(PAUSED, 409)
    if not is_fresh(proof):
        raise Refused(OLD, 409)
    return proof


async def _newest(session: AsyncSession, proof: GitHubRepository, branch: str) -> str:
    """Asks GitHub, which also shows that the panel can really read it. Nothing is held open meanwhile."""
    client = client_of(await must_be_set_up(session))
    await session.commit()
    head = await client.head(proof.installation_id, proof.repository_id, branch)
    if head is None:
        raise Refused(NO_BRANCH, 409)
    return head


async def _forget_hooks(session: AsyncSession, team: str, app: str) -> list[str]:
    """Or every push would be deployed twice. Gives their addresses."""
    hooks = list(await session.scalars(
        select(DeployHook).where(DeployHook.tenant_id == team, DeployHook.project == app)
    ))
    for hook in hooks:
        await session.delete(hook)
    return [hook_url(hook.id) for hook in hooks]


def _said(link: GitHubLink) -> str:
    return f"{link.full_name}, pushes {'on' if link.pushes else 'off'}, previews {'on' if link.previews else 'off'}"


async def make_app(console: ConsoleService, asked: AppIn) -> AppAddedOut:
    """A new app from one of the team's repositories, in a project that is there or in a new one."""
    session, team = console.session, console.team or ""
    proof = await _may_be_linked(session, team, asked.repository_id)
    branch = str(clean_setting("branch", asked.branch or proof.default_branch))
    head = await _newest(session, proof, branch)

    async def together(made: AsyncSession, app: str) -> None:
        # Somebody may have disconnected in the meantime.
        still = await _may_be_linked(made, team, asked.repository_id)
        await _forget_hooks(made, team, app)
        link = GitHubLink(
            tenant_id=team, project=app, repository_id=still.repository_id, full_name=still.full_name,
            pushes=asked.pushes, previews=asked.previews, head_seen=head,
        )
        made.add(link)
        record(made, console.admin, "github_app.link", app, _said(link))

    address = f"{WEB}/{proof.full_name}"
    if not asked.project:
        return await console.create(asked.name, address, branch, together=together)
    return await console.add_app(
        asked.project, asked.environment, asked.name, address, branch, together=together
    )


class AppOnGitHub:
    """The part of GitHub in one app's Git settings."""

    def __init__(self, console: ConsoleService, slug: str, env: str, name: str | None) -> None:
        self.console, self.slug, self.env, self.name = console, slug, env, name
        self.session, self.team = console.session, console.team or ""

    async def _app(self) -> WorkspaceApp:
        app = await self.console.app_of(self.slug, self.env, self.name)
        if await self.console.preview_of(app.external_id):
            raise Refused("A preview follows its app. Change this in the app it was made from.", 409)
        if await app_origin(self.session, self.team, app.external_id) != "git":
            raise Refused("Only an app from Git can use the GitHub connection.", 404)
        return app

    async def show(self, old_webhooks: list[str] | None = None) -> AppGitHubOut:
        app = (await self._app()).external_id
        ready = await the_app(self.session) is not None
        link = await link_of(self.session, self.team, app)
        if link is not None:
            access = await access_of(self.session, link)
            return AppGitHubOut(
                ready=ready, linked=True, problem=access.problem, note=link.note,
                repository=access.proof.full_name if access.proof else link.full_name,
                pushes=link.pushes, previews=link.previews, old_webhooks=old_webhooks or [],
            )
        name = _name_in((await AppSettingsService(self.session).get(self.team, app)).repository)
        proof = await _proof_named(self.session, self.team, name)
        return AppGitHubOut(
            ready=ready, linked=False, repository=proof.full_name if proof else name,
            can_link=CanLinkOut(fresh=is_fresh(proof)) if proof else None,
        )

    async def change(self, pushes: bool, previews: bool) -> AppGitHubOut:
        app = (await self._app()).external_id
        link = await link_of(self.session, self.team, app)
        if link is None:
            return await self._move_over(app, pushes, previews)
        if pushes and not link.pushes:
            # What was pushed in between was left out on purpose. The next push counts.
            link.head_seen, link.carried_by, link.tried_again = "", "", False
        link.pushes, link.previews, link.note = pushes, previews, ""
        record(self.session, self.console.admin, "github_app.change", app, _said(link))
        await self.session.commit()
        return await self.show()

    async def _move_over(self, app: str, pushes: bool, previews: bool) -> AppGitHubOut:
        """An app that was read by its address. What is live stays as it is until the next push."""
        settings = AppSettingsService(self.session)
        config = await settings.get(self.team, app)
        named = await _proof_named(self.session, self.team, _name_in(config.repository))
        if named is None:
            raise Refused(NOT_YOURS, 404)
        proof = await _may_be_linked(self.session, self.team, named.repository_id)
        head = await _newest(self.session, proof, config.branch)
        # Nobody removes the app or links it as well before this is saved.
        await QuotaService(self.session, self.team).wait_turn()
        await self._app()
        now = await settings.keep_source(self.team, app)
        if (now.repository, now.branch) != (config.repository, config.branch):
            raise Refused("The Git settings were changed just now. Look at them and try again.", 409)
        await _may_be_linked(self.session, self.team, named.repository_id)
        if await link_of(self.session, self.team, app) is None:
            link = GitHubLink(
                tenant_id=self.team, project=app, repository_id=proof.repository_id, full_name=proof.full_name,
                pushes=pushes, previews=previews, head_seen=head,
            )
            self.session.add(link)
            old = await _forget_hooks(self.session, self.team, app)
            record(self.session, self.console.admin, "github_app.link", app, _said(link))
        else:
            old = []
        await self.session.commit()
        return await self.show(old)

    async def end(self) -> AppGitHubOut:
        """The app goes on running, and is read by its address again."""
        app = (await self._app()).external_id
        link = await link_of(self.session, self.team, app)
        if link is not None:
            record(self.session, self.console.admin, "github_app.unlink", app, link.full_name)
            await back_to_addresses(self.session, [link])
            await self.session.delete(link)
            await self.session.commit()
        return await self.show()
