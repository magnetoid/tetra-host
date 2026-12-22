"""`/api/v1`: what the console's Domains screens need besides the endpoints in ``api/routes.py``."""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.contracts import DomainSummary, NewAddress, ProjectAddresses, RoutingStatus
from app.api.deps import get_current_api_admin, require_plugin, require_team_manager
from app.config import get_settings
from app.db import DB_SESSION
from app.models import AdminUser, WorkspaceApp
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.models.team import TEAM_MANAGERS
from app.models.workspace import ENV_PREVIEW, ENV_PRODUCTION
from app.modules.console.routes import get_console
from app.modules.console.service import ConsoleService
from app.modules.domains.service import IMPORTED, DomainsService
from app.modules.domains.summaries import domain_summaries, domain_summary
from app.services.app_origin import app_origin
from app.services.audit import record
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.edge_status import edge_status

router = APIRouter(
    prefix="/api/v1", tags=["api"], dependencies=[Depends(require_plugin("domains"))]
)

NO_APP = "Add an app first. A domain opens an app."
PREVIEW = "A preview only has its automatic address."


@router.get("/domains/routing", response_model=RoutingStatus)
async def api_domains_routing(
    admin: AdminUser = Depends(get_current_api_admin),
) -> RoutingStatus:
    """Whether visitors can reach the apps on this server. Why not is for platform admins."""
    status = await edge_status(DockerEngine(docker_bin=get_settings().docker_bin))
    reason = status.reason if admin.role == ROLE_PLATFORM_ADMIN else ""
    return RoutingStatus(works=status.works, reason=reason)


async def _why_not(session: AsyncSession, team: str, kind: str, app: WorkspaceApp | None) -> str:
    if app is None:
        return NO_APP
    if kind == ENV_PREVIEW:
        return PREVIEW
    if await app_origin(session, team, app.external_id) == "imported":
        return IMPORTED
    return ""


@router.get("/console/projects/{slug}/domains", response_model=ProjectAddresses)
async def api_console_domains(
    slug: str,
    request: Request,
    env: str = ENV_PRODUCTION,
    app: str | None = None,
    console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> ProjectAddresses:
    """The addresses of an app, its main one if none is named."""
    environment, found = await console.find_app(slug, env, app)
    note = await _why_not(session, console.team, environment.kind, found)
    rows = (
        await DomainsService().list_for_tenant(session, console.team, found.external_id)
        if found
        else []
    )
    return ProjectAddresses(
        app=found.external_id if found else None,
        addresses=await domain_summaries(request, rows),
        automatic=(found.domain or None) if found else None,
        can_add=not note and admin.role in TEAM_MANAGERS,
        note=note,
    )


@router.post(
    "/console/projects/{slug}/domains", response_model=DomainSummary, status_code=201
)
async def api_console_add_domain(
    slug: str,
    payload: NewAddress,
    request: Request,
    env: str = ENV_PRODUCTION,
    console: ConsoleService = Depends(get_console, scope="function"),
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(require_team_manager),
) -> DomainSummary:
    environment, found = await console.find_app(slug, env, payload.app)
    if note := await _why_not(session, console.team, environment.kind, found):
        raise HTTPException(status_code=409, detail=note)
    try:
        domain = await DomainsService().add_for_tenant(
            session, console.team, project=payload.app, hostname=payload.hostname
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except DockerEngineError as exc:
        raise HTTPException(status_code=exc.code or 502, detail=exc.message) from exc
    record(session, admin, "domain.add", domain.hostname)
    # Looking takes seconds, in which nobody else could write.
    await session.commit()
    return await domain_summary(request, domain)
