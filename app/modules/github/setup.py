"""The panel's own GitHub App: GitHub makes it from what is sent here, and gives back its keys."""

import json
import re
from collections.abc import Iterable
from ipaddress import ip_address
from secrets import token_hex
from urllib.parse import urlsplit

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import session_scope
from app.models import AppSettings
from app.models.github import (
    THE_APP,
    TRIP_SETUP,
    GitHubAppSetup,
    GitHubConnection,
    GitHubDelivery,
    GitHubLink,
    GitHubRepository,
)
from app.modules.deploys.app_settings import AppSettingsService
from app.modules.github import trips
from app.modules.github.schemas import SetupOut, ToGitHubOut
from app.modules.github.trips import Traveller
from app.services.audit import record
from app.services.github_app import WEB, AppKeys, GitHubApp, SetupBroken, convert
from app.services.refusals import Refused
from app.services.secrets import decrypt, encrypt
from app.times import aware

NOT_SET_UP = "GitHub isn't set up on this panel yet. A platform admin does that once."
TAKEN = "GitHub is set up already. Setting it up again disconnects every team."
_LONGEST_NAME = 34
_ORGANIZATION = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
PUSHES = "/api/v1/webhooks/github-app"


async def the_app(session: AsyncSession) -> GitHubAppSetup | None:
    return await session.get(GitHubAppSetup, THE_APP)


async def must_be_set_up(session: AsyncSession) -> GitHubAppSetup:
    row = await the_app(session)
    if row is None:
        raise Refused(NOT_SET_UP, 409)
    return row


def client_of(row: GitHubAppSetup) -> GitHubApp:
    secret, key = decrypt(row.client_secret_enc), decrypt(row.private_key_enc)
    if not secret or not key:
        raise SetupBroken("The panel can't read its key for GitHub. A platform admin has to set up GitHub again.")
    return GitHubApp(AppKeys(row.client_id, secret, key))


def _on_the_internet(address: str) -> bool:
    try:
        parts = urlsplit(address)
        host = parts.hostname or ""
    except ValueError:
        return False
    try:
        return parts.scheme == "https" and ip_address(host).is_global
    except ValueError:
        return parts.scheme == "https" and "." in host and not host.endswith((".local", ".localhost", ".test"))


def in_the_way() -> str:
    """Why GitHub couldn't reach this panel, or ""."""
    settings = get_settings()
    for name, address in (("BASE_URL", settings.base_url), ("CONSOLE_URL", settings.console_url)):
        if not _on_the_internet(address):
            return f"GitHub has to reach this panel. Set {name} to its public address with https://, and restart it."
    return ""


async def show(session: AsyncSession) -> SetupOut:
    row, settings = await the_app(session), get_settings()
    if row is None:
        return SetupOut(ready=False, problem=in_the_way())
    return SetupOut(
        ready=True, problem="", name=row.name, owner=row.owner, address=f"{WEB}/apps/{row.slug}",
        made_at=aware(row.made_at), heard_at=aware(row.heard_at) if row.heard_at else None, broken=row.broken,
        moved=(row.base_url, row.console_url) != (settings.base_url, settings.console_url),
        teams=await session.scalar(select(func.count(func.distinct(GitHubConnection.tenant_id)))) or 0,
        apps=await session.scalar(select(func.count()).select_from(GitHubLink)) or 0,
    )


def _manifest() -> str:
    settings, end = get_settings(), f" {token_hex(3)}"  # Names are unique in all of GitHub.
    return json.dumps({
        "name": settings.app_name[: _LONGEST_NAME - len(end)].strip() + end,
        "url": settings.console_url,
        "description": "Deploys the repositories you choose, on every push.",
        "hook_attributes": {"url": f"{settings.base_url}{PUSHES}", "active": True},
        "redirect_url": f"{settings.console_url}/auth/github/setup",
        "callback_urls": [f"{settings.console_url}/auth/github/callback"],
        "request_oauth_on_install": True,
        "public": True,  # Or only its owner could install it, and not the teams of this panel.
        "default_events": ["push", "repository"],
        # Deployments are for showing them at GitHub. Asked for later, everybody would have to agree again.
        "default_permissions": {"contents": "read", "metadata": "read", "deployments": "write"},
    })


async def begin(session: AsyncSession, who: Traveller, organization: str, replace: bool) -> ToGitHubOut:
    if problem := in_the_way():
        raise Refused(problem, 409)
    if await the_app(session) is not None and not replace:
        raise Refused(TAKEN, 409)
    if organization and not _ORGANIZATION.fullmatch(organization):
        raise Refused("That isn't the name of an organization at GitHub.")
    state = await trips.begin(TRIP_SETUP, who, replaces=replace)
    whose = f"organizations/{organization}/" if organization else ""
    return ToGitHubOut(address=f"{WEB}/{whose}settings/apps/new?state={state}", manifest=_manifest())


async def back_to_addresses(session: AsyncSession, links: Iterable[GitHubLink]) -> None:
    """Their apps are read by address from now on. It has to be today's: after a renaming somebody
    else can have the old name at GitHub, and with it a repository of their own."""
    settings = AppSettingsService(session)
    for link in links:
        name = await session.scalar(select(GitHubRepository.full_name).where(
            GitHubRepository.tenant_id == link.tenant_id, GitHubRepository.repository_id == link.repository_id
        ))
        if name and name != link.full_name:
            await settings.keep_source(link.tenant_id, link.project)
            await session.execute(
                update(AppSettings).where(AppSettings.tenant_id == link.tenant_id, AppSettings.project == link.project)
                .values(repository=f"{WEB}/{name}").execution_options(synchronize_session="fetch")
            )


async def finish(who: Traveller, code: str, state: str) -> None:
    trip = await trips.end(TRIP_SETUP, who, state)
    async with session_scope() as session:
        if await the_app(session) is not None and not trip.replaces:
            raise Refused(TAKEN, 409)
    made, settings = await convert(code), get_settings()
    async with session_scope() as session:
        if await the_app(session) is not None:
            if not trip.replaces:
                raise Refused(TAKEN, 409)
            await back_to_addresses(session, await session.scalars(select(GitHubLink)))
            # Their numbers belong to the app that goes.
            for model in (GitHubLink, GitHubRepository, GitHubConnection, GitHubDelivery, GitHubAppSetup):
                await session.execute(delete(model))
        session.add(GitHubAppSetup(
            app_id=int(made["id"]), slug=str(made["slug"]), name=str(made.get("name") or made["slug"]),
            owner=str((made.get("owner") or {}).get("login") or ""), client_id=str(made["client_id"]),
            client_secret_enc=encrypt(made["client_secret"]), webhook_secret_enc=encrypt(made["webhook_secret"]),
            private_key_enc=encrypt(made["pem"]), base_url=settings.base_url, console_url=settings.console_url,
        ))
        record(session, who.person, "github_app.setup", str(made["slug"]), "Again" if trip.replaces else "")
