"""A team's connection with GitHub, and which repositories it may read.

A repository is a team's only when one of its people administers it at GitHub. What comes back in an
address is never believed: the panel asks GitHub with that person's own sign-in, once.
"""

import base64
import hashlib
from collections import defaultdict
from datetime import timedelta
from secrets import token_urlsafe
from urllib.parse import urlencode
from uuid import uuid4

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import AdminUser
from app.models.github import (
    TRIP_CONNECT,
    GitHubAppSetup,
    GitHubConnection,
    GitHubLink,
    GitHubRepository,
)
from app.modules.github import trips
from app.modules.github.schemas import (
    ConnectedOut,
    ConnectionOut,
    GitHubOut,
    RepositoriesOut,
    RepositoryOut,
    ToGitHubOut,
)
from app.modules.github.setup import client_of, must_be_set_up, the_app
from app.modules.github.trips import Traveller
from app.services.audit import record
from app.services.github_app import WEB, Installation
from app.services.refusals import Refused
from app.services.secrets import decrypt
from app.times import aware, utc_now

# So long a proof is good for making a new app. Apps that are there go on.
FRESH = timedelta(days=7)
_PAGE = 30


def _within_the_console(path: str) -> str:
    """Where to come back to. Never to another site."""
    good = path.startswith("/") and not path.startswith("//") and "\\" not in path and path.isprintable()
    return path if good else "/"


async def _way_to_sign_in(client_id: str, who: Traveller, back_to: str) -> str:
    verifier = token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = await trips.begin(TRIP_CONNECT, who, verifier=verifier, back_to=back_to)
    return f"{WEB}/login/oauth/authorize?" + urlencode({
        "client_id": client_id, "redirect_uri": f"{get_settings().console_url}/auth/github/callback",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })


async def _way_to_choose(slug: str, who: Traveller, back_to: str) -> str:
    return f"{WEB}/apps/{slug}/installations/new?state={await trips.begin(TRIP_CONNECT, who, back_to=back_to)}"


async def begin(session: AsyncSession, who: Traveller, back_to: str, choose: bool) -> ToGitHubOut:
    """Signing in comes first: an account that gave the panel its repositories before is never sent
    back from the page for choosing them."""
    row, back_to = await must_be_set_up(session), _within_the_console(back_to)
    if choose:
        return ToGitHubOut(address=await _way_to_choose(row.slug, who, back_to))
    return ToGitHubOut(address=await _way_to_sign_in(row.client_id, who, back_to))


async def finish(session: AsyncSession, who: Traveller, code: str, state: str) -> ConnectedOut:
    row = await must_be_set_up(session)
    trip = await trips.end(TRIP_CONNECT, who, state)
    await session.commit()  # Nothing is held open while GitHub answers.
    async with client_of(row).person(code, decrypt(trip.verifier_enc)) as person:
        login, found = await person.login(), await person.installations()
    theirs = [one for one in found if one.repositories]
    if not theirs:
        if trip.verifier_enc:  # They only signed in so far.
            return ConnectedOut(back_to="", install=await _way_to_choose(row.slug, who, trip.back_to))
        return ConnectedOut(back_to=trip.back_to, nothing=True)
    await _keep(who, login, theirs)
    return ConnectedOut(back_to=trip.back_to)


async def _keep(who: Traveller, login: str, found: list[Installation]) -> None:
    """Adds what this person proved. What others in the team proved stays."""
    team, now = who.person.tenant_id or "", utc_now()
    async with session_scope() as session:
        dialect = sqlite if session.get_bind().dialect.name == "sqlite" else postgresql

        async def save(model, rows: list[dict], which: list[str]) -> None:
            made = dialect.insert(model.__table__)
            others = {name: made.excluded[name] for name in rows[0] if name not in {"id", *which}}
            await session.execute(made.on_conflict_do_update(index_elements=which, set_=others), rows)

        await save(GitHubRepository, [
            {"id": str(uuid4()), "tenant_id": team, "installation_id": one.id, "repository_id": repository.id,
             "full_name": repository.full_name[:200], "private": repository.private,
             "default_branch": repository.default_branch[:255], "pushed_at": repository.pushed_at, "proven_at": now}
            for one in found for repository in one.repositories
        ], ["tenant_id", "repository_id"])
        # They came back, so GitHub knows the console's address.
        await session.execute(update(GitHubAppSetup).values(console_url=get_settings().console_url))
        counted = await _proofs(session, team)
        await save(GitHubConnection, [
            {"id": str(uuid4()), "tenant_id": team, "installation_id": one.id, "account": one.account[:100],
             "connected_by": who.person.email, "github_login": login[:100], "connected_at": now, "suspended": False,
             "left_out": max(0, len(one.repositories) + one.left_out - counted.get(one.id, 0))}
            for one in found
        ], ["tenant_id", "installation_id"])
        repositories = sum(len(one.repositories) for one in found)
        record(
            session, who.person, "github_app.connect", ", ".join(one.account for one in found),
            f"As {login} at GitHub, {repositories} {'repository' if repositories == 1 else 'repositories'}",
        )


async def _proofs(session: AsyncSession, team: str) -> dict[int, int]:
    """How many repositories each of its accounts gives a team."""
    return dict((await session.execute(
        select(GitHubRepository.installation_id, func.count())
        .where(GitHubRepository.tenant_id == team).group_by(GitHubRepository.installation_id)
    )).all())


async def _apps(session: AsyncSession, team: str) -> dict[int, list[str]]:
    """The team's apps by the repository they are made from."""
    found = defaultdict(list)
    for repository, project in (await session.execute(
        select(GitHubLink.repository_id, GitHubLink.project)
        .where(GitHubLink.tenant_id == team).order_by(GitHubLink.project)
    )).all():
        found[repository].append(project)
    return found


async def show(session: AsyncSession, team: str) -> GitHubOut:
    counted = await _proofs(session, team)
    apps = defaultdict(list)
    for installation, project in (await session.execute(
        select(GitHubRepository.installation_id, GitHubLink.project)
        .join(GitHubLink, (GitHubLink.repository_id == GitHubRepository.repository_id)
              & (GitHubLink.tenant_id == GitHubRepository.tenant_id))
        .where(GitHubRepository.tenant_id == team).order_by(GitHubLink.project)
    )).all():
        apps[installation].append(project)
    rows = await session.scalars(
        select(GitHubConnection).where(GitHubConnection.tenant_id == team).order_by(GitHubConnection.account)
    )
    return GitHubOut(ready=await the_app(session) is not None, connections=[
        ConnectionOut(
            id=row.id, account=row.account, connected_by=row.connected_by, github_login=row.github_login,
            connected_at=aware(row.connected_at), suspended=row.suspended, left_out=row.left_out,
            repositories=counted.get(row.installation_id, 0), apps=apps[row.installation_id],
        )
        for row in rows
    ])


def is_fresh(proof: GitHubRepository) -> bool:
    return utc_now() - aware(proof.proven_at) < FRESH


async def repositories(session: AsyncSession, team: str, search: str, page: int) -> RepositoriesOut:
    """What the team can make an app from, the one pushed to last first."""
    of_team = [
        GitHubRepository.tenant_id == team,
        GitHubRepository.installation_id.in_(
            select(GitHubConnection.installation_id).where(
                GitHubConnection.tenant_id == team, GitHubConnection.suspended.is_(False)
            )
        ),
        *(GitHubRepository.full_name.icontains(word, autoescape=True) for word in search.split()[:5]),
    ]
    total = await session.scalar(select(func.count()).select_from(GitHubRepository).where(*of_team)) or 0
    pages = max(1, -(-total // _PAGE))
    page = min(max(page, 1), pages)
    rows = await session.scalars(
        select(GitHubRepository).where(*of_team).order_by(
            GitHubRepository.pushed_at.is_(None), GitHubRepository.pushed_at.desc(), GitHubRepository.full_name
        ).limit(_PAGE).offset((page - 1) * _PAGE)
    )
    apps = await _apps(session, team)
    return RepositoriesOut(total=total, page=page, pages=pages, repositories=[
        RepositoryOut(
            id=row.repository_id, name=row.full_name, private=row.private, default_branch=row.default_branch,
            pushed_at=aware(row.pushed_at) if row.pushed_at else None, fresh=is_fresh(row),
            apps=apps.get(row.repository_id, []),
        )
        for row in rows
    ])


async def disconnect(session: AsyncSession, person: AdminUser, connection_id: str) -> None:
    """Only for this team. At GitHub nothing changes, because other teams may have the same account,
    and the apps go on running. They say why at the next deployment."""
    team = person.tenant_id or ""
    row = await session.scalar(
        select(GitHubConnection).where(GitHubConnection.id == connection_id, GitHubConnection.tenant_id == team)
    )
    if row is None:
        raise Refused("Your team has no such connection.", 404)
    for model in (GitHubRepository, GitHubConnection):
        await session.execute(
            delete(model).where(model.tenant_id == team, model.installation_id == row.installation_id)
            .execution_options(synchronize_session=False)
        )
    record(session, person, "github_app.disconnect", row.account)
