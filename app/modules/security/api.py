"""What to put right: in a project, and in all of them for the Security page."""

from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_plugin
from app.db import DB_SESSION
from app.modules.console.api import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.modules.security.checks import Check, SecurityChecks

router = APIRouter(
    prefix="/api/v1/console", tags=["api"], dependencies=[Depends(require_plugin("security"))]
)


class FoundOut(Out):
    """``path`` is the console's page where it is put right."""

    name: str
    detail: str = ""
    path: str = ""


class SecurityCheckOut(Out):
    """``unknown``: it couldn't be looked at now."""

    id: str
    title: str
    text: str
    state: Literal["fix", "ok", "unknown"]
    found: list[FoundOut]


class SecurityOut(Out):
    """The worst first."""

    checks: list[SecurityCheckOut]


class ProjectToFixOut(Out):
    slug: str
    name: str
    checks: list[SecurityCheckOut]


class ToFixOut(Out):
    """Only what isn't in order. ``team`` is what counts for all projects."""

    team: list[SecurityCheckOut]
    projects: list[ProjectToFixOut]


def _out(checks: list[Check]) -> list[SecurityCheckOut]:
    return [SecurityCheckOut.model_validate(c, from_attributes=True) for c in checks]


@router.get("/security", response_model=ToFixOut)
async def api_console_security_to_fix(
    console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> ToFixOut:
    team, projects = await SecurityChecks(console, session).to_fix()
    return ToFixOut(team=_out(team), projects=[
        ProjectToFixOut(slug=project.slug, name=project.name, checks=_out(checks)) for project, checks in projects
    ])


@router.get("/projects/{slug}/security", response_model=SecurityOut)
async def api_console_security(
    slug: str,
    console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> SecurityOut:
    checks = await SecurityChecks(console, session).run(slug)
    return SecurityOut(checks=_out(checks))
