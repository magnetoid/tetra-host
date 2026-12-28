"""`/api/v1/console/activity` and `/api/v1/console/team`: the signed-in person's own team."""

from collections.abc import AsyncIterator
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.console import view
from app.modules.console.team import TeamConsoleService
from app.modules.workspaces.service import WorkspaceError

router = APIRouter(prefix="/api/v1/console", tags=["api"])


async def get_team_console(
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> AsyncIterator[TeamConsoleService]:
    try:
        yield TeamConsoleService(session, admin)
    except WorkspaceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


TeamConsole = Depends(get_team_console, scope="function")


class TeamIn(view.Out):
    name: str = Field(max_length=200)


@router.get("/activity", response_model=view.ActivityOut)
async def api_console_activity(
    limit: int = 50, before: datetime | None = None, action: str = "", project: str = "",
    team: TeamConsoleService = TeamConsole,
) -> view.ActivityOut:
    """What happened in the team, newest first. `before` is the `at` of the last event seen, and
    `project` the address of a project, for its changes alone."""
    return await team.activity(limit=limit, before=before, action=action, project=project)


@router.get("/team", response_model=view.TeamOut)
async def api_console_team(team: TeamConsoleService = TeamConsole) -> view.TeamOut:
    return await team.about()


@router.patch("/team", response_model=view.TeamOut)
async def api_console_rename_team(payload: TeamIn, team: TeamConsoleService = TeamConsole) -> view.TeamOut:
    """Owners and admins rename the team. Its address stays."""
    return await team.rename(payload.name)
