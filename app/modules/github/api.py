"""`/api/v1/admin/github` and `/api/v1/github`: the panel's GitHub App, and a team's connection."""

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_current_api_admin,
    require_platform_admin,
    require_plugin,
    require_sign_in,
    require_team_manager,
)
from app.db import DB_SESSION
from app.models import AdminUser
from app.models.workspace import ENV_PRODUCTION
from app.modules.console.api import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import AppAddedOut
from app.modules.github import connecting, hearing, setup
from app.modules.github.links import AppOnGitHub, make_app
from app.modules.github.schemas import (
    AppGitHubIn,
    AppGitHubOut,
    AppIn,
    CameBackIn,
    ConnectedOut,
    ConnectIn,
    GitHubOut,
    RepositoriesOut,
    SetupIn,
    SetupOut,
    ToGitHubOut,
)
from app.modules.github.trips import Traveller
from app.services.refusals import Refused

router = APIRouter(prefix="/api/v1", tags=["api"])

_PLATFORM = [Depends(require_plugin("github", level="platform")), Depends(require_platform_admin)]
_TEAM = [Depends(require_plugin("github"))]
_MANAGER = [*_TEAM, Depends(require_team_manager)]


def traveller(request: Request, person: AdminUser = Depends(require_sign_in)) -> Traveller:
    """Only a person in a browser can go to GitHub and come back: no API key and no AI app."""
    return Traveller.of(person, request.headers["authorization"])


@router.get("/admin/github", response_model=SetupOut, dependencies=_PLATFORM)
async def api_github_setup(session: AsyncSession = DB_SESSION) -> SetupOut:
    return await setup.show(session)


@router.post("/admin/github/setup", response_model=ToGitHubOut, dependencies=_PLATFORM)
async def api_github_begin_setup(
    body: SetupIn, who: Traveller = Depends(traveller), session: AsyncSession = DB_SESSION
) -> ToGitHubOut:
    return await setup.begin(session, who, body.organization.strip(), body.replace)


@router.post("/admin/github/setup/finish", response_model=SetupOut, dependencies=_PLATFORM)
async def api_github_finish_setup(
    body: CameBackIn, who: Traveller = Depends(traveller), session: AsyncSession = DB_SESSION
) -> SetupOut:
    await setup.finish(who, body.code, body.state)
    return await setup.show(session)


@router.get("/github", response_model=GitHubOut, dependencies=_TEAM)
async def api_github(
    person: AdminUser = Depends(get_current_api_admin), session: AsyncSession = DB_SESSION
) -> GitHubOut:
    """The accounts at GitHub that the team connected."""
    return await connecting.show(session, person.tenant_id or "")


@router.post("/github/connect", response_model=ToGitHubOut, dependencies=_MANAGER)
async def api_github_connect(
    body: ConnectIn, who: Traveller = Depends(traveller), session: AsyncSession = DB_SESSION
) -> ToGitHubOut:
    return await connecting.begin(session, who, body.back_to, body.choose)


@router.post("/github/connect/finish", response_model=ConnectedOut, dependencies=_MANAGER)
async def api_github_finish_connect(
    body: CameBackIn, who: Traveller = Depends(traveller), session: AsyncSession = DB_SESSION
) -> ConnectedOut:
    return await connecting.finish(session, who, body.code, body.state)


@router.get("/github/repositories", response_model=RepositoriesOut, dependencies=_TEAM)
async def api_github_repositories(
    search: str = Query(default="", max_length=200), page: int = Query(default=1, ge=1, le=1000),
    person: AdminUser = Depends(get_current_api_admin), session: AsyncSession = DB_SESSION,
) -> RepositoriesOut:
    return await connecting.repositories(session, person.tenant_id or "", search, page)


@router.delete(
    "/github/connections/{connection_id}", status_code=204, response_class=Response, dependencies=_MANAGER
)
async def api_github_disconnect(
    connection_id: str, person: AdminUser = Depends(get_current_api_admin),
    session: AsyncSession = DB_SESSION,
) -> Response:
    """Also with an API key, as `tetra` has one: it only takes access away."""
    await connecting.disconnect(session, person, connection_id)
    return Response(status_code=204)


@router.post("/github/apps", response_model=AppAddedOut, status_code=201, dependencies=_MANAGER)
async def api_github_make_app(
    body: AppIn, console: ConsoleService = Depends(get_console, scope="function")
) -> AppAddedOut:
    """An app from one of the team's repositories. Its first deployment starts right away."""
    return await make_app(console, body)


def _on_github(
    slug: str, app: str | None = None, env: str = ENV_PRODUCTION,
    console: ConsoleService = Depends(get_console, scope="function"),
) -> AppOnGitHub:
    return AppOnGitHub(console, slug, env, app)


@router.get("/console/projects/{slug}/github", response_model=AppGitHubOut, dependencies=_TEAM)
async def api_console_app_github(app: AppOnGitHub = Depends(_on_github)) -> AppGitHubOut:
    """Whether an app is made from a connected repository, and what a push does."""
    return await app.show()


@router.put("/console/projects/{slug}/github", response_model=AppGitHubOut, dependencies=_MANAGER)
async def api_console_change_app_github(
    body: AppGitHubIn, app: AppOnGitHub = Depends(_on_github)
) -> AppGitHubOut:
    """Changes what a push does. An app that isn't made from a connected repository yet is from now on,
    and its own webhooks end."""
    return await app.change(body.pushes, body.previews)


@router.delete("/console/projects/{slug}/github", response_model=AppGitHubOut, dependencies=_MANAGER)
async def api_console_end_app_github(app: AppOnGitHub = Depends(_on_github)) -> AppGitHubOut:
    return await app.end()


@router.post("/webhooks/github-app")
async def api_github_app_webhook(request: Request, session: AsyncSession = DB_SESSION) -> JSONResponse:
    """For GitHub, which signs what it sends."""
    body = bytearray()
    async for part in request.stream():
        body += part
        if len(body) > hearing.LARGEST:
            raise Refused("Too large.", 413)
    await hearing.signed_by_github(session, bytes(body), request.headers.get("X-Hub-Signature-256"))
    status, answer = await hearing.heard(
        session, request.headers.get("X-GitHub-Event", ""), request.headers.get("X-GitHub-Delivery", ""), bytes(body)
    )
    return JSONResponse(status_code=status, content=answer)
