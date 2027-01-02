"""Pushes that the panel didn't hear of, because it was down or GitHub couldn't reach it: GitHub
doesn't send them again. Looked for at the start, and then once an hour."""

import logging
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update

from app.db import session_scope
from app.models import Deployment
from app.models.deployment import KIND_DEPLOYMENT, STATUS_ERROR
from app.models.github import GitHubDelivery, GitHubLink, GitHubRepository, GitHubTrip
from app.modules.deploys.app_settings import AppSettingsService
from app.modules.deploys.recovery import INTERRUPTED
from app.modules.github.hearing import compare, deploy_newest, links_that_may, start
from app.modules.github.links import NO_BRANCH, mark_broken
from app.modules.github.setup import client_of, the_app
from app.services.github_app import AccessGone, GitHubApp, GitHubProblem, SetupBroken, Suspended

logger = logging.getLogger(__name__)

# GitHub sends one again for three days, when somebody asks for it there.
_DELIVERIES_KEPT = timedelta(days=4)
_TRIPS_KEPT = timedelta(days=1)


async def look() -> None:
    async with session_scope() as session:
        row = await the_app(session)
        accounts = list(await session.scalars(select(GitHubRepository.installation_id).distinct()))
    if row is None:
        return
    for account in accounts:
        await compare(account)
    async with session_scope() as session:
        links = [
            (link.id, link.tenant_id, link.project)
            for link in await links_that_may(session, GitHubLink.pushes.is_(True))
        ]
    try:
        client = client_of(row)
        for link in links:
            try:
                await _look_at(client, *link)
            except SetupBroken:
                raise
            except Exception:  # noqa: BLE001 — one app's trouble must not keep the others back
                logger.exception("missed pushes of '%s' couldn't be looked for", link[2])
    except SetupBroken:
        logger.warning("GitHub doesn't take the panel's key any more")
        await mark_broken(True)
        return
    if links:
        await mark_broken(False)


async def _look_at(client: GitHubApp, link_id: str, team: str, app: str) -> None:
    async with session_scope() as session:
        link = await session.get(GitHubLink, link_id)
        proof = link and await session.scalar(select(GitHubRepository).where(
            GitHubRepository.tenant_id == team, GitHubRepository.repository_id == link.repository_id
        ))
        if link is None or proof is None:
            return
        seen, tried = link.head_seen, link.tried_again
        config = await AppSettingsService(session).get(team, app)
    try:
        head = await client.head(proof.installation_id, proof.repository_id, config.branch)
    except SetupBroken:
        raise
    except (AccessGone, Suspended) as exc:
        await _note(link_id, exc.message)
        return
    except GitHubProblem:
        return  # No answer says nothing. The next hour asks again.
    if head is None:
        await _note(link_id, NO_BRANCH)
        return
    async with session_scope() as session:
        last = await session.scalar(
            select(Deployment).where(
                Deployment.tenant_id == team, Deployment.project == app, Deployment.removed_at.is_(None)
            ).order_by(Deployment.created_at.desc()).limit(1)
        )
        built = await session.scalar(
            select(Deployment.commit).where(
                Deployment.tenant_id == team, Deployment.project == app, Deployment.kind == KIND_DEPLOYMENT,
                Deployment.removed_at.is_(None),
            ).order_by(Deployment.created_at.desc()).limit(1)
        )
        cut_off = (
            last is not None and last.status == STATUS_ERROR and last.error == INTERRUPTED
            and last.kind == KIND_DEPLOYMENT and last.started_by == "" and last.ref == config.branch
        )
        if head != seen and (not seen or built == head):
            # Nothing was missed: it is the first look, or somebody deployed it by hand.
            await session.execute(
                update(GitHubLink).where(GitHubLink.id == link_id, GitHubLink.head_seen == seen)
                .values(head_seen=head, tried_again=False).execution_options(synchronize_session=False)
            )
            return
        if head == seen:
            if not cut_off or tried:
                return
            again = await session.execute(
                update(GitHubLink).where(GitHubLink.id == link_id, GitHubLink.tried_again.is_(False))
                .values(tried_again=True).execution_options(synchronize_session=False)
            )
            if again.rowcount != 1:
                return
    if head == seen:
        logger.info("the panel stopped while it deployed a push to '%s', so it tries again", app)
        await start(team, app)
    else:
        logger.info("a push to '%s' was missed", app)
        await deploy_newest(team, app, head)


async def _note(link_id: str, note: str) -> None:
    async with session_scope() as session:
        await session.execute(
            update(GitHubLink).where(GitHubLink.id == link_id).values(note=note[:300])
            .execution_options(synchronize_session=False)
        )


async def tidy(now: datetime) -> None:
    async with session_scope() as session:
        await session.execute(delete(GitHubTrip).where(GitHubTrip.expires_at < now - _TRIPS_KEPT))
        await session.execute(delete(GitHubDelivery).where(GitHubDelivery.at < now - _DELIVERIES_KEPT))
