"""Whether an app that runs has the variables that are saved now.

A deployment keeps two hashes: of the variables that the app got, and of those that its build got.
They tell that something is different, never what it was."""

import json
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Deployment
from app.modules.deploys.app_settings import AppSettingsService
from app.modules.deploys.records import live_version, preview_of
from app.modules.deploys.variables import AppVariables
from app.services.app_origin import app_origin
from app.services.repository import same_repository
from app.services.secrets import keyed_hash


def seen(env: dict[str, str], for_build: dict[str, str]) -> dict[str, str]:
    """``key`` tells hashes apart that were made with another secret of the panel."""
    return {"key": keyed_hash("")[:16], "app": _hash(env), "build": _hash(for_build)}


def _hash(env: dict[str, str]) -> str:
    # The port is the panel's to give.
    return keyed_hash(json.dumps(sorted((k, v) for k, v in env.items() if k != "PORT")))


def with_env(saved: dict[str, str] | None, env: dict[str, str]) -> dict[str, str]:
    """The same build, started with these. ``build`` is empty when nobody knows what it got."""
    now = seen(env, {})
    return now | {"build": saved["build"] if saved and saved["key"] == now["key"] else ""}


def compare(saved: dict[str, str] | None, now: dict[str, str]) -> bool | None:
    """Whether something is different. None: nobody knows."""
    if not saved or saved["key"] != now["key"]:
        return None
    if saved["app"] != now["app"]:
        return True
    return saved["build"] != now["build"] if saved["build"] else None


async def started_with(session: AsyncSession, deployment_id: str, env: dict[str, str]) -> None:
    """An image that was there already is started with these."""
    if (row := await session.get(Deployment, deployment_id)) is not None:
        row.variables_seen = with_env(row.variables_seen, env)


@dataclass(frozen=True, slots=True)
class Waiting:
    # Whether the app gets something else with its next deployment. None: nobody knows.
    changes: bool | None
    # The commit to deploy for that without newer code. Empty when there is nothing to apply, or no
    # such commit.
    applies: str
    # Variables to enter again: the panel can't read them, or can't fill them in.
    unreadable: list[str]


async def waiting(session: AsyncSession, tenant_id: str | None, project: str) -> Waiting:
    if await app_origin(session, tenant_id, project) != "git":
        return Waiting(None, "", [])
    live = await live_version(session, tenant_id, project)
    preview = await preview_of(session, tenant_id, project)
    variables = AppVariables(session, tenant_id, preview.project if preview else project)
    if (unreadable := await variables.unreadable()) or live is None:
        return Waiting(None, "", unreadable)
    env = await variables.filled_in()
    for_build, _ = await variables.for_build(env)
    changes = compare(live.variables_seen, seen(env, for_build))
    if preview or changes is False:
        return Waiting(changes, "", [])
    config = await AppSettingsService(session).get(tenant_id, project)
    return Waiting(changes, live.commit if same_repository(live.git_url, config.repository) else "", [])
