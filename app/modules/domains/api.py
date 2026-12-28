"""`/api/v1/domains`: the apps' own domains, for `tetra`, AI apps and the console, and which of them get
a certificate."""

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import ActionResponse, ProviderSummary, engine_error, paginate
from app.api.deps import get_current_api_admin, require_team_manager
from app.config import get_settings
from app.db import DB_SESSION
from app.models import AdminUser, WorkspaceApp
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.models.domain import DOMAIN_VERIFIED
from app.models.team import TEAM_MANAGERS
from app.models.workspace import ENV_PREVIEW, ENV_PRODUCTION
from app.modules.console.api import get_console
from app.modules.console.service import ConsoleService
from app.modules.domains.overview import DomainsOverviewService
from app.modules.domains.schemas import (
    DomainOverviewEntry,
    DomainRequest,
    DomainsOverviewResponse,
    DomainSummary,
    NewAddress,
    ProjectAddresses,
    RoutingStatus,
)
from app.modules.domains.service import IMPORTED, DomainsService
from app.modules.domains.summaries import domain_summaries, domain_summary
from app.services.app_origin import app_origin
from app.services.audit import record
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.edge_status import edge_status

router = APIRouter(prefix="/api/v1", tags=["api"])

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


@router.get("/domains/overview", response_model=DomainsOverviewResponse)
async def api_domains_overview(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DomainsOverviewResponse:
    """Every domain the account owns, joined by apex: DNS zone, mail and the
    hostnames routed to its services. A provider that is down degrades only its part."""
    overview = await DomainsOverviewService(request, session).load(current_admin.tenant_id)
    return DomainsOverviewResponse(
        providers=[ProviderSummary(**asdict(p)) for p in overview.providers],
        domains=[DomainOverviewEntry.model_validate(asdict(d)) for d in overview.domains],
    )


@router.post("/domains", response_model=DomainSummary)
async def api_add_domain(
    payload: DomainRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> DomainSummary:
    service = DomainsService()
    try:
        domain = await service.add_for_tenant(
            session, current_admin.tenant_id, project=payload.project, hostname=payload.hostname
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except DockerEngineError as exc:
        raise engine_error(exc) from exc
    record(session, current_admin, "domain.add", domain.hostname)
    # Looking takes seconds, in which nobody else could write.
    await session.commit()
    return await domain_summary(request, domain)


@router.get("/domains", response_model=list[DomainSummary])
async def api_list_domains(
    request: Request,
    response: Response,
    project: str | None = None,
    under: str | None = None,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[DomainSummary]:
    """``under`` leaves only this domain and the names below it."""
    service = DomainsService()
    domains = await service.list_for_tenant(session, current_admin.tenant_id, project)
    if under:
        apex = under.strip(".").lower()
        domains = [d for d in domains if f".{d.hostname}".endswith(f".{apex}")]
    return await domain_summaries(request, paginate(response, domains, limit, offset))


@router.post("/domains/{domain_id}/verify", response_model=DomainSummary)
async def api_verify_domain(
    domain_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> DomainSummary:
    service = DomainsService.for_request(request)
    before = await service.get_for_tenant(session, current_admin.tenant_id, domain_id)
    proven = before is not None and before.status == DOMAIN_VERIFIED
    try:
        domain = await service.verify_for_tenant(session, current_admin.tenant_id, domain_id)
    except DockerEngineError as exc:
        raise engine_error(exc) from exc
    if not proven:
        record(session, current_admin, "domain.verify", domain.hostname)
        await session.commit()
    return await domain_summary(request, domain)


@router.delete("/domains/{domain_id}", response_model=ActionResponse)
async def api_delete_domain(
    domain_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DomainsService.for_request(request)
    domain = await service.get_for_tenant(session, current_admin.tenant_id, domain_id)
    if domain is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Domain not found.")
    try:
        await service.delete_for_tenant(session, current_admin.tenant_id, domain_id)
    except DockerEngineError as exc:
        raise engine_error(exc) from exc
    record(session, current_admin, "domain.delete", domain.hostname)
    await session.commit()
    message = f"{domain.hostname} is deleted."
    if await service.still_answers(domain):
        message += " The app still opens there until its next deployment."
    return ActionResponse(message=message)


@router.get("/edge/ask")
async def api_edge_ask(
    domain: str = "",
    session: AsyncSession = DB_SESSION,
) -> dict[str, bool]:
    """Caddy On-Demand TLS 'ask' endpoint — unauthenticated by design (Caddy is the
    caller); answers 200 only for a verified tenant domain, else 404. No data leaks."""
    if await DomainsService().is_hostname_verified(session, domain):
        return {"ok": True}
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown domain.")
