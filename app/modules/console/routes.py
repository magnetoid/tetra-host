"""`/api/v1/console/projects`: projects the way ``apps/console`` shows them.

The team is always the signed-in person's own. ``env`` is the slug of an environment and ``app``
the name of an app in it; left out, they mean production and its main app.
"""

from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin
from app.db import DB_SESSION
from app.models import AdminUser
from app.models.workspace import ENV_PRODUCTION
from app.modules.console import map as project_map
from app.modules.console import view
from app.modules.console.service import (
    ConsoleService,
    ProjectNotEmpty,
    ReferencesInTheWay,
    Variable,
)
from app.modules.workspaces.service import WorkspaceError
from app.services.app_logs import DEFAULT_LINES, MOST_LINES, Period
from app.services.docker_engine import DockerEngineError
from app.services.quota import QuotaExceeded

router = APIRouter(prefix="/api/v1/console/projects", tags=["api"])


class In(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class NewApp(In):
    name: str
    repository: str
    branch: str = "main"


class DeployIn(In):
    env: str = ENV_PRODUCTION
    app: str | None = None
    commit: str = ""


class MoveIn(In):
    # The environment's id: of this project or of another one of the team.
    environment: str


class MakeLiveIn(In):
    env: str


class GeneralIn(In):
    name: str | None = None
    main_app: str | None = None


class EnvironmentIn(In):
    name: str = Field(max_length=200)


class PushesIn(In):
    previews: bool = True


class PushHookOut(BaseModel):
    url: str
    secret: str
    pushes: str


class PlaceIn(In):
    card: str = Field(max_length=200, pattern=r"^(service|[a-z_]+\.[a-z_]+):.+$")
    x: int = Field(ge=-100_000, le=100_000)
    y: int = Field(ge=-100_000, le=100_000)


class PlacesIn(In):
    places: list[PlaceIn] = Field(max_length=project_map.MOST_PLACES)
    # Where the rest is shown. Kept only for cards without a place, so that nothing jumps once one was moved.
    others: list[PlaceIn] = Field(default=[], max_length=project_map.MOST_PLACES)


class VariableIn(In):
    key: str
    value: str = Field(max_length=65_536)
    secret: bool = False


class VariablesIn(In):
    variables: list[VariableIn] = Field(max_length=200)


async def get_console(
    request: Request,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> AsyncIterator[ConsoleService]:
    """The service, with its refusals turned into answers."""
    try:
        yield ConsoleService(session, admin, request)
    except WorkspaceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except DockerEngineError as exc:
        raise HTTPException(status_code=exc.code or 502, detail=exc.message) from exc
    except QuotaExceeded as exc:
        # Plans only limit how many apps there are.
        apps = "1 app" if exc.limit == 1 else f"{exc.limit} apps"
        raise HTTPException(
            status_code=402, detail=f"Your plan allows {apps}. Remove one, or ask for a larger plan."
        ) from exc


Console = Depends(get_console, scope="function")


@router.get("", response_model=list[view.ProjectSummaryOut])
async def api_console_projects(console: ConsoleService = Console) -> list[view.ProjectSummaryOut]:
    return await console.projects()


@router.post("", response_model=view.AppAddedOut, status_code=201)
async def api_console_create_project(payload: NewApp, console: ConsoleService = Console) -> view.AppAddedOut:
    """A new project with one app, whose first deployment starts right away."""
    return await console.create(payload.name, payload.repository, payload.branch)


@router.get("/{slug}", response_model=view.ProjectDetailOut)
async def api_console_project(
    slug: str, env: str = ENV_PRODUCTION, console: ConsoleService = Console
) -> view.ProjectDetailOut:
    return await console.project(slug, env)


@router.delete("/{slug}", status_code=204, response_class=Response)
async def api_console_delete_project(slug: str, console: ConsoleService = Console) -> Response:
    """Only an empty project. Otherwise 409, with what is ``left`` in it."""
    try:
        await console.delete(slug)
    except ProjectNotEmpty as exc:
        return JSONResponse({"detail": str(exc), "left": exc.left}, status_code=409)
    return Response(status_code=204)


@router.post("/{slug}/apps", response_model=view.AppAddedOut, status_code=201)
async def api_console_add_app(
    slug: str, payload: NewApp, env: str = ENV_PRODUCTION, console: ConsoleService = Console
) -> view.AppAddedOut:
    return await console.add_app(slug, env, payload.name, payload.repository, payload.branch)


@router.get("/{slug}/map", response_model=view.MapOut)
async def api_console_map(
    slug: str, env: str = ENV_PRODUCTION, console: ConsoleService = Console
) -> view.MapOut:
    """What the map shows beside the project's services: what failed, data, arrows and places."""
    return await project_map.read_map(console, slug, env)


@router.put("/{slug}/map/places", status_code=204, response_class=Response)
async def api_console_arrange_map(
    slug: str, payload: PlacesIn, env: str = ENV_PRODUCTION, console: ConsoleService = Console
) -> Response:
    """Move these cards, for everybody in the team. The others stay where they are."""
    moved, others = ({p.card: (p.x, p.y) for p in given} for given in (payload.places, payload.others))
    await project_map.arrange(console, slug, env, moved, others)
    return Response(status_code=204)


@router.delete("/{slug}/map/places", status_code=204, response_class=Response)
async def api_console_tidy_map(
    slug: str, env: str = ENV_PRODUCTION, console: ConsoleService = Console
) -> Response:
    """Forget where the cards were put, so that the map arranges itself."""
    await project_map.tidy_up(console, slug, env)
    return Response(status_code=204)


@router.get("/{slug}/apps/{app}", response_model=view.AppDetailOut)
async def api_console_app(
    slug: str, app: str, env: str = ENV_PRODUCTION, console: ConsoleService = Console
) -> view.AppDetailOut:
    """One app: what is live of it, and the parts it is made of."""
    return await console.app(slug, env, app)


@router.post("/{slug}/services/{service_id}/move", response_model=view.ServiceOut)
async def api_console_move_service(
    slug: str, service_id: str, payload: MoveIn, env: str = ENV_PRODUCTION,
    console: ConsoleService = Console,
) -> view.ServiceOut | JSONResponse:
    """409 with the ``variables`` to change first, which only work inside one environment."""
    try:
        return await console.move_service(slug, env, service_id, to_environment_id=payload.environment)
    except ReferencesInTheWay as exc:
        return JSONResponse({"detail": str(exc), "variables": exc.variables}, status_code=409)


@router.delete("/{slug}/services/{service_id}", status_code=204, response_class=Response)
async def api_console_remove_service(
    slug: str, service_id: str, confirm: str = "", data: bool = False, env: str = ENV_PRODUCTION,
    console: ConsoleService = Console,
) -> Response:
    """``confirm`` is the service's name. ``data`` also deletes an imported or template app's
    volumes; a database's data and backups always go."""
    await console.remove_service(slug, env, service_id, confirm=confirm, data=data)
    return Response(status_code=204)


@router.delete("/{slug}/kept-data/{kept_id}", status_code=204, response_class=Response)
async def api_console_delete_kept_data(
    slug: str, kept_id: str, confirm: str = "", console: ConsoleService = Console
) -> Response:
    """For good: the data of an app that was removed without it. ``confirm`` is the app's name."""
    await console.delete_kept_data(slug, kept_id, confirm=confirm)
    return Response(status_code=204)


@router.post("/{slug}/environments", response_model=view.EnvironmentOut, status_code=201)
async def api_console_add_environment(
    slug: str, payload: EnvironmentIn, console: ConsoleService = Console
) -> view.EnvironmentOut:
    """A staging environment. Add an app there, or move one, to use it."""
    return await console.add_environment(slug, payload.name)


@router.delete("/{slug}/environments/{env}", status_code=204, response_class=Response)
async def api_console_delete_environment(slug: str, env: str, console: ConsoleService = Console) -> Response:
    """An empty environment, or a preview with its app."""
    await console.delete_environment(slug, env)
    return Response(status_code=204)


@router.get("/{slug}/deployments", response_model=list[view.DeploymentOut])
async def api_console_deployments(
    slug: str, env: str = ENV_PRODUCTION, app: str | None = None, console: ConsoleService = Console
) -> list[view.DeploymentOut]:
    """Newest first, without logs."""
    return await console.deployments(slug, env, app)


@router.get("/{slug}/deployments/{deployment_id}", response_model=view.DeploymentOut)
async def api_console_deployment(
    slug: str, deployment_id: str, console: ConsoleService = Console
) -> view.DeploymentOut:
    return await console.deployment(slug, deployment_id)


@router.post("/{slug}/deployments/{deployment_id}/cancel", response_model=view.DeploymentOut)
async def api_console_cancel(
    slug: str, deployment_id: str, console: ConsoleService = Console
) -> view.DeploymentOut:
    return await console.cancel(slug, deployment_id)


@router.post("/{slug}/deployments/{deployment_id}/rollback", response_model=view.DeploymentOut, status_code=201)
async def api_console_roll_back(
    slug: str, deployment_id: str, console: ConsoleService = Console
) -> view.DeploymentOut:
    return await console.roll_back(slug, deployment_id)


@router.post("/{slug}/deploy", response_model=view.DeploymentOut, status_code=201)
async def api_console_deploy(
    slug: str, payload: DeployIn, console: ConsoleService = Console
) -> view.DeploymentOut:
    return await console.deploy(slug, payload.env, payload.app, payload.commit)


@router.post("/{slug}/make-live", response_model=view.DeploymentOut, status_code=201)
async def api_console_make_live(
    slug: str, payload: MakeLiveIn, console: ConsoleService = Console
) -> view.DeploymentOut:
    """Deploy the version of a preview to the app it was made from."""
    return await console.make_live(slug, payload.env)


@router.get("/{slug}/logs", response_model=view.LogsOut)
async def api_console_logs(
    slug: str, env: str = ENV_PRODUCTION, app: str | None = None, period: Period | None = None,
    lines: int = Query(DEFAULT_LINES, ge=1, le=MOST_LINES), console: ConsoleService = Console,
) -> view.LogsOut:
    """The newest ``lines`` an app wrote, oldest first. ``period`` leaves out what is older."""
    return await console.logs(slug, env, app, period=period, lines=lines)


@router.get("/{slug}/cards/logs", response_model=view.LogsCardOut)
async def api_console_logs_card(
    slug: str, env: str = ENV_PRODUCTION, console: ConsoleService = Console
) -> view.LogsCardOut:
    return await console.logs_card(slug, env)


@router.get("/{slug}/volumes", response_model=view.VolumesOut)
async def api_console_volumes(
    slug: str, env: str = ENV_PRODUCTION, app: str | None = None, console: ConsoleService = Console
) -> view.VolumesOut:
    """Where the app keeps data that outlives a restart."""
    return await console.volumes(slug, env, app)


@router.get("/{slug}/variables", response_model=view.VariablesOut)
async def api_console_variables(
    slug: str, env: str = ENV_PRODUCTION, app: str | None = None, console: ConsoleService = Console
) -> view.VariablesOut:
    return await console.variables(slug, env, app)


@router.put("/{slug}/variables", response_model=view.VariablesOut)
async def api_console_set_variables(
    slug: str, payload: VariablesIn, env: str = ENV_PRODUCTION, app: str | None = None,
    console: ConsoleService = Console,
) -> view.VariablesOut:
    """Add or change the given ones; the others stay. They count from the next deployment."""
    return await console.set_variables(
        slug, env, app, [Variable(v.key, v.value, v.secret) for v in payload.variables]
    )


@router.delete("/{slug}/variables/{key}", response_model=view.VariablesOut)
async def api_console_delete_variable(
    slug: str, key: str, env: str = ENV_PRODUCTION, app: str | None = None,
    console: ConsoleService = Console,
) -> view.VariablesOut:
    return await console.delete_variable(slug, env, app, key)


@router.get("/{slug}/settings/general", response_model=dict[str, str])
async def api_console_general(
    slug: str, env: str = ENV_PRODUCTION, console: ConsoleService = Console
) -> dict[str, str]:
    return await console.general(slug, env)


@router.patch("/{slug}/settings/general", response_model=dict[str, str])
async def api_console_change_general(
    slug: str, payload: GeneralIn, env: str = ENV_PRODUCTION, console: ConsoleService = Console
) -> dict[str, str]:
    return await console.change_general(slug, env, payload.name, payload.main_app)


@router.post("/{slug}/settings/git/pushes", response_model=PushHookOut, status_code=201)
async def api_console_turn_on_pushes(
    slug: str, payload: PushesIn, env: str = ENV_PRODUCTION, app: str | None = None,
    console: ConsoleService = Console,
) -> PushHookOut:
    """Deploy each push to the app's branch. The secret for GitHub is shown only in this answer."""
    pushes, secret = await console.turn_on_pushes(slug, env, app, payload.previews)
    return PushHookOut(url=pushes["pushUrl"], secret=secret, pushes=pushes["pushes"])


@router.delete("/{slug}/settings/git/pushes", response_model=dict[str, str])
async def api_console_turn_off_pushes(
    slug: str, env: str = ENV_PRODUCTION, app: str | None = None, console: ConsoleService = Console
) -> dict[str, str]:
    return await console.turn_off_pushes(slug, env, app)


@router.get("/{slug}/settings/{section}", response_model=dict[str, str])
async def api_console_settings(
    slug: str, section: str, env: str = ENV_PRODUCTION, app: str | None = None,
    console: ConsoleService = Console,
) -> dict[str, str]:
    """``git``, ``build`` or ``health-check``, for an app from Git."""
    return await console.app_settings(slug, env, app, section, {})


@router.patch("/{slug}/settings/{section}", response_model=dict[str, str])
async def api_console_change_settings(
    slug: str, section: str, payload: dict[str, str], env: str = ENV_PRODUCTION,
    app: str | None = None, console: ConsoleService = Console,
) -> dict[str, str]:
    return await console.app_settings(slug, env, app, section, payload)
