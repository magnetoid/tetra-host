"""`/api/v1/console/projects/{slug}/security`: what to put right in a project."""

from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_plugin
from app.db import DB_SESSION
from app.modules.console.api import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.modules.security.checks import SecurityChecks

router = APIRouter(
    prefix="/api/v1/console/projects", tags=["api"], dependencies=[Depends(require_plugin("security"))]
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


@router.get("/{slug}/security", response_model=SecurityOut)
async def api_console_security(
    slug: str,
    console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
) -> SecurityOut:
    checks = await SecurityChecks(console, session).run(slug)
    return SecurityOut(checks=[SecurityCheckOut.model_validate(c, from_attributes=True) for c in checks])
