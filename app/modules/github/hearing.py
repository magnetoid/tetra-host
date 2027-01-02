"""What GitHub tells the panel: pushes, and that access was taken away.

One address for every team. The signature says that it is GitHub. Whose a push is, its
installation, repository and branch say together: a name alone never does.
"""

import asyncio
import json
import logging
from collections.abc import Coroutine
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import Deployment, Tenant
from app.models.deployment import KIND_DEPLOYMENT, STATUS_QUEUED
from app.models.github import (
    GitHubAppSetup,
    GitHubConnection,
    GitHubDelivery,
    GitHubLink,
    GitHubRepository,
)
from app.modules.deploys.app_settings import AppSettingsService
from app.modules.deploys.service import DeploysService
from app.modules.github.setup import client_of, the_app
from app.services.builder import BuildError
from app.services.docker_engine import DockerEngineError
from app.services.github_app import MOST_REPOSITORIES, GitHubProblem
from app.services.github_webhook import branch_from_ref, push_ref, verify_signature
from app.services.plugin_state import PluginStateService
from app.services.quota import QuotaExceeded
from app.services.refusals import Refused
from app.services.secrets import decrypt
from app.times import utc_now

logger = logging.getLogger(__name__)

# GitHub sends no more than this.
LARGEST = 25 * 1024 * 1024
_LONGEST_BRANCH = 120
_IGNORED = {"ok": True, "ignored": True}
# Instead of a deployment, in GitHubLink.carried_by.
STARTING, FAILED = "starting", "failed"
_starting: set[tuple[str, str]] = set()
TOO_LONG = f"The branch's name has more than {_LONGEST_BRANCH} characters."

_going: set[asyncio.Task] = set()


def _beside(work: Coroutine[Any, Any, None]) -> None:
    """GitHub waits ten seconds for an answer, and Docker may take longer."""
    task = asyncio.create_task(work)
    _going.add(task)
    task.add_done_callback(_going.discard)


async def done() -> None:
    """Every push that GitHub was told is taken has started its deployment, or said why not."""
    while _going:
        await asyncio.gather(*list(_going), return_exceptions=True)


async def leave_pushes() -> None:
    """While the panel stops. One that takes too long is found by the look after the start."""
    if _going:
        await asyncio.wait(list(_going), timeout=10)


async def signed_by_github(session: AsyncSession, body: bytes, signature: str | None) -> None:
    """Before anything in it is read."""
    row = await the_app(session)
    if row is None:
        raise Refused("Not Found", 404)
    if not verify_signature(decrypt(row.webhook_secret_enc), body, signature):
        raise Refused("Invalid signature.", 401)
    await session.execute(
        # GitHub found the panel, so it knows this address.
        update(GitHubAppSetup).values(heard_at=utc_now(), base_url=get_settings().base_url)
        .execution_options(synchronize_session=False)
    )


def _number(payload: dict, what: str) -> int:
    found = payload.get(what)
    number = found.get("id") if isinstance(found, dict) else None
    return number if isinstance(number, int) and not isinstance(number, bool) else 0


async def heard(session: AsyncSession, event: str, delivery: str, body: bytes) -> tuple[int, dict]:
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise Refused("Invalid JSON.") from exc
    installation = _number(payload, "installation") if isinstance(payload, dict) else 0
    if event == "ping":
        return 200, {"ok": True, "pong": True}
    if not installation:
        return 200, _IGNORED
    if event == "push":
        return await _pushed(session, installation, delivery, payload)
    action = payload.get("action")
    if event == "installation":
        if action == "deleted":
            await _forget(session, installation)
        elif action in {"suspend", "unsuspend"}:
            await session.execute(
                update(GitHubConnection).where(GitHubConnection.installation_id == installation)
                .values(suspended=action == "suspend").execution_options(synchronize_session=False)
            )
    elif event == "installation_repositories" and action == "removed":
        # Changing from all repositories to chosen ones comes with an empty list.
        gone = [one["id"] for one in payload.get("repositories_removed") or [] if isinstance(one.get("id"), int)]
        if gone:
            await take_away(session, installation, set(gone))
        await session.commit()
        _beside(compare(installation))
    elif event == "repository" and action == "renamed":
        name, number = payload["repository"].get("full_name"), _number(payload, "repository")
        if isinstance(name, str) and name:
            await session.execute(
                update(GitHubRepository).where(
                    GitHubRepository.installation_id == installation, GitHubRepository.repository_id == number
                ).values(full_name=name[:200]).execution_options(synchronize_session=False)
            )
    else:
        return 200, _IGNORED
    return 200, {"ok": True}


# ── Access that was taken away ─────────────────────────────────────────────
# It stays away: whoever wants it back connects again, and proves it again.


async def _forget(session: AsyncSession, installation: int) -> None:
    for model in (GitHubRepository, GitHubConnection):
        await session.execute(
            delete(model).where(model.installation_id == installation).execution_options(synchronize_session=False)
        )


async def take_away(session: AsyncSession, installation: int, repositories: set[int]) -> None:
    numbers = sorted(repositories)
    for start in range(0, len(numbers), 500):
        await session.execute(
            delete(GitHubRepository).where(
                GitHubRepository.installation_id == installation,
                GitHubRepository.repository_id.in_(numbers[start : start + 500]),
            ).execution_options(synchronize_session=False)
        )


async def compare(installation: int) -> None:
    """Takes away what the account no longer gives. Only a whole answer counts."""
    async with session_scope() as session:
        row = await the_app(session)
        known = set(await session.scalars(
            select(GitHubRepository.repository_id).where(GitHubRepository.installation_id == installation)
        ))
    if row is None or not known:
        return
    try:
        given = await client_of(row).readable(installation)
    except GitHubProblem as exc:
        logger.info("what installation %s gives couldn't be read: %s", installation, type(exc).__name__)
        return
    if len(given) < MOST_REPOSITORIES and (gone := known - given):
        async with session_scope() as session:
            await take_away(session, installation, gone)


# ── Pushes ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Push:
    team: str
    app: str
    branch: str
    after: str
    deleted: bool


async def links_that_may(
    session: AsyncSession, *where: Any
) -> list[GitHubLink]:
    """Links with access, of teams that are active and have the plugin."""
    rows = list(await session.scalars(
        select(GitHubLink).join(
            GitHubRepository, (GitHubRepository.tenant_id == GitHubLink.tenant_id)
            & (GitHubRepository.repository_id == GitHubLink.repository_id),
        ).join(
            GitHubConnection, (GitHubConnection.tenant_id == GitHubRepository.tenant_id)
            & (GitHubConnection.installation_id == GitHubRepository.installation_id),
        ).join(Tenant, Tenant.id == GitHubLink.tenant_id)
        .where(GitHubConnection.suspended.is_(False), *where).order_by(GitHubLink.made_at, GitHubLink.id)
    ))
    plugins, may = PluginStateService(session, get_settings()), []
    for link in rows:
        team = await session.get(Tenant, link.tenant_id)
        if team is not None and team.is_active and await plugins.is_on("github", link.tenant_id):
            may.append(link)
    return may


async def _pushed(
    session: AsyncSession, installation: int, delivery: str, payload: dict
) -> tuple[int, dict]:
    branch, after = branch_from_ref(push_ref(payload)), str(payload.get("after") or "")[:64]
    if not branch or not delivery or len(delivery) > 64:
        return 200, _IGNORED
    taken = []
    for link in await links_that_may(
        session, GitHubRepository.installation_id == installation,
        GitHubRepository.repository_id == _number(payload, "repository"),
    ):
        config = await AppSettingsService(session).get(link.tenant_id, link.project)
        its_own, deleted = branch == config.branch, payload.get("deleted") is True
        if (its_own and (deleted or not link.pushes)) or not (its_own or deleted or link.previews):
            continue
        if len(branch) > _LONGEST_BRANCH:
            link.note = TOO_LONG
            continue
        if await _claim(session, delivery, link):
            taken.append(Push(link.tenant_id, link.project, branch, after, deleted))
    await session.commit()
    if not taken:
        return 200, _IGNORED
    _beside(_take(delivery, taken))
    return 202, {"ok": True, "apps": len(taken)}


async def _claim(session: AsyncSession, delivery: str, link: GitHubLink) -> bool:
    """Of the same push twice, also at the same moment, one is taken."""
    dialect = sqlite if session.get_bind().dialect.name == "sqlite" else postgresql
    made = await session.execute(dialect.insert(GitHubDelivery).values(
        delivery_id=delivery, tenant_id=link.tenant_id, project=link.project, at=utc_now(),
    ).on_conflict_do_nothing())
    return made.rowcount == 1


async def _take(delivery: str, pushes: list[Push]) -> None:
    for push in pushes:
        started = False
        try:
            started = await _one(push)
        except Exception:  # noqa: BLE001 — one app's trouble must not keep the others back
            logger.exception("a push to '%s' couldn't be taken", push.app)
        if not started:  # Sent again, it is tried again.
            async with session_scope() as session:
                await session.execute(delete(GitHubDelivery).where(
                    GitHubDelivery.delivery_id == delivery, GitHubDelivery.tenant_id == push.team,
                    GitHubDelivery.project == push.app,
                ))


async def _one(push: Push) -> bool:
    service = DeploysService(None)
    async with session_scope() as session:
        config = await AppSettingsService(session).get(push.team, push.app)
        port = await AppSettingsService(session).port(push.team, push.app)
    if push.branch == config.branch:
        return await deploy_newest(push.team, push.app, push.after)
    try:
        if push.deleted:
            await service.teardown_preview_for_branch(push.team, push.app, push.branch)
        else:
            await service.deploy_preview_for_tenant(
                push.team, git_url=config.repository, branch=push.branch, project=push.app, port=port,
            )
    except (DockerEngineError, BuildError, Refused, QuotaExceeded) as exc:
        await _write(push.team, push.app, note=_why(exc))
        return False
    await _write(push.team, push.app, note="")
    return True


def _why(exc: Exception) -> str:
    return str(getattr(exc, "message", "") or getattr(exc, "reason", "") or "It couldn't be deployed.")[:300]


async def _write(team: str, app: str, **values: object) -> None:
    async with session_scope() as session:
        await session.execute(
            update(GitHubLink).where(GitHubLink.tenant_id == team, GitHubLink.project == app).values(**values)
            .execution_options(synchronize_session=False)
        )


async def deploy_newest(team: str, app: str, head: str, *, since: str | None = None) -> bool:
    """Deploys the newest commit of the app's branch, which is ``head``, once: a push and the look
    for missed ones can both find it. ``since`` is what the look saw before, and when a push came in
    between, the look is out of date."""
    this_app = (GitHubLink.tenant_id == team, GitHubLink.project == app)
    async with session_scope() as session:
        link = (await session.execute(select(GitHubLink.head_seen, GitHubLink.carried_by).where(*this_app))).first()
        if link is None or (link.head_seen == head and link.carried_by != FAILED):
            return True
        if since is not None and link.head_seen != since:
            return True
        config = await AppSettingsService(session).get(team, app)
        mine = await session.execute(
            update(GitHubLink)
            .where(*this_app, GitHubLink.head_seen == link.head_seen, GitHubLink.carried_by == link.carried_by)
            .values(head_seen=head, carried_by=STARTING, tried_again=False, note="")
            .execution_options(synchronize_session=False)
        )
        if mine.rowcount != 1:
            return True
        # One that still waits for its turn reads the branch later than now, so it will have this commit.
        waits = await session.scalar(select(Deployment.id).where(
            Deployment.tenant_id == team, Deployment.project == app, Deployment.status == STATUS_QUEUED,
            Deployment.kind == KIND_DEPLOYMENT, Deployment.commit == "", Deployment.ref == config.branch,
            Deployment.removed_at.is_(None),
        ).limit(1))
        if waits:
            await session.execute(
                update(GitHubLink).where(*this_app).values(carried_by=waits)
                .execution_options(synchronize_session=False)
            )
            return True
    return await _start(team, app, head)


async def deploy_again(team: str, app: str, head: str, carrier: str) -> None:
    """``head`` was acted on, but ``carrier`` never came to it."""
    if carrier == STARTING and (team, app) in _starting:
        return
    async with session_scope() as session:
        mine = await session.execute(
            update(GitHubLink).where(
                GitHubLink.tenant_id == team, GitHubLink.project == app, GitHubLink.head_seen == head,
                GitHubLink.carried_by == carrier,
            ).values(carried_by=STARTING, tried_again=carrier not in (STARTING, FAILED), note="")
            .execution_options(synchronize_session=False)
        )
    if mine.rowcount == 1:
        await _start(team, app, head)


async def _start(team: str, app: str, head: str) -> bool:
    """However it ends, it is written down. When not even that works, it stays "starting", and the
    next look takes it up."""
    _starting.add((team, app))
    try:
        why = ""
        try:
            carrier = await start(team, app)
        except (DockerEngineError, BuildError, Refused, QuotaExceeded) as exc:
            carrier, why = FAILED, _why(exc)
            logger.info("a push to '%s' wasn't deployed: %s", app, why)
        except Exception as exc:  # noqa: BLE001 — such as a database that is busy
            carrier, why = FAILED, _why(exc)
            logger.exception("a push to '%s' couldn't be deployed", app)
        async with session_scope() as session:
            await session.execute(
                update(GitHubLink).where(
                    GitHubLink.tenant_id == team, GitHubLink.project == app, GitHubLink.head_seen == head,
                    GitHubLink.carried_by == STARTING,
                ).values(carried_by=carrier, note=why).execution_options(synchronize_session=False)
            )
        return carrier != FAILED
    finally:
        _starting.discard((team, app))


async def start(team: str, app: str) -> str:
    service = DeploysService(None)
    async with session_scope() as session:
        settings = AppSettingsService(session)
        config, port = await settings.get(team, app), await settings.port(team, app)
    try:
        return await service.redeploy_for_tenant(
            team, git_url=config.repository, ref=config.branch, project=app, port=port
        )
    except DockerEngineError as exc:
        if exc.code != 404:
            raise
    return await service.deploy_again(team, app)  # Its first deployment failed, and gave its place back.
