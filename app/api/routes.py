import json
import logging
from dataclasses import asdict
from datetime import datetime
from typing import TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.api.contracts import (
    AcceptInviteRequest,
    AccountUpdateRequest,
    ActionResponse,
    AddonZonesResponse,
    AddonZoneSummary,
    AdminResponse,
    AdminSummary,
    AiChatRequest,
    AiChatResponse,
    AiChatUsage,
    AiKeyCreated,
    AiKeyProvisionRequest,
    AiKeySummary,
    AiKeyUpdateRequest,
    AiModelSummary,
    AiStatusResponse,
    AiUsageEventSummary,
    AiUsageReport,
    ApiTokenCreated,
    ApiTokenSummary,
    AppActionResponse,
    AppComputeResponse,
    AppComputeSample,
    AppEnvVarRequest,
    AppEnvVarSummary,
    AppInstallRequest,
    AppMount,
    AppTemplateSummary,
    AppVolumesResponse,
    AuditEventSummary,
    AuditLogResponse,
    AuthResponse,
    BucketCreated,
    BucketProvisionRequest,
    BucketSummary,
    BuildDiagnosis,
    CachePurgeRequest,
    CloudflarePlanSummary,
    CreateApiTokenRequest,
    CreateNotificationChannelRequest,
    CreateUptimeMonitorRequest,
    CreditBalanceResponse,
    CreditTopupRequest,
    CreditTransactionSummary,
    DashboardMetrics,
    DashboardResponse,
    DeployHookCreated,
    DeployHookRequest,
    DeployHookSummary,
    DeploymentStatus,
    DeployStartResponse,
    DnsExportResponse,
    DnsImportRequest,
    DNSRecordCreateRequest,
    DNSRecordSummary,
    DNSRecordUpdateRequest,
    DNSRecordUse,
    DNSResponse,
    DnssecUpdateRequest,
    DNSZoneSummary,
    DomainOverviewEntry,
    DomainRequest,
    DomainsOverviewResponse,
    DomainSummary,
    Done,
    ErrorDiagnosis,
    ForgotRequest,
    GitDeployRequest,
    InfraServerCreated,
    InfraServerCreateRequest,
    InfraServerSummary,
    InstalledAppSummary,
    InviteCreateRequest,
    InviteCreateResponse,
    InvitePreviewResponse,
    JobCreateRequest,
    JobRunSummary,
    JobUpdateRequest,
    MailAliasCreateRequest,
    MailAliasSummary,
    MailAppPasswordCreateRequest,
    MailAppPasswordCreateResponse,
    MailAppPasswordSummary,
    MailboxChanged,
    MailboxCreateRequest,
    MailboxEditRequest,
    MailboxSummary,
    MailDkimResponse,
    MailDnsRecordReport,
    MailDomainCreateRequest,
    MailDomainCreateResponse,
    MailDomainSummary,
    MailQuarantineActionRequest,
    MailQuarantineDeleteRequest,
    MailQuarantineItem,
    MailRelayhostCreateRequest,
    MailRelayhostCreateResponse,
    MailRelayhostSummary,
    MailResponse,
    MeSummary,
    NotificationChannelCreated,
    NotificationChannelSummary,
    NotificationTestResult,
    PasswordChangeRequest,
    PasswordChangeResponse,
    PhotoRequest,
    PlanActivateRequest,
    PlanCreateRequest,
    PlanSummary,
    PlanUpdateRequest,
    PlatformAiSummary,
    PlatformOverview,
    PlatformResourceUsage,
    PlatformRevenue,
    PlatformTotals,
    PreviewSummary,
    PriceQuote,
    PricingRuleRequest,
    PricingRuleSummary,
    ProjectAnalytics,
    ProjectErrors,
    ProviderSummary,
    RecentDeployment,
    ResellableServiceSummary,
    ResellerChargeSummary,
    ResetRequest,
    RoleChangeRequest,
    ScheduledJobSummary,
    ServiceActivateResponse,
    ServiceReferenceTarget,
    SignInWays,
    SignupRequest,
    SSOAuthorizeResponse,
    SSOCallbackRequest,
    SSOConfigRequest,
    SSOConfigResponse,
    StatusComponent,
    StatusResponse,
    StorageStatusResponse,
    TeamInviteSummary,
    TeamMemberSummary,
    TeamResponse,
    TenantAdminCreateRequest,
    TenantCreateRequest,
    TenantCreditOverview,
    TenantPlanRequest,
    TenantResourceCreateRequest,
    TenantResourceSummary,
    TenantStatusCounts,
    TenantSummary,
    TwoFactorDisableRequest,
    TwoFactorEnableRequest,
    TwoFactorEnableResponse,
    TwoFactorSetupResponse,
    TwoFactorStatus,
    UptimeMonitorSummary,
    UsageResponse,
    ZoneAnalytics,
    ZoneAnalyticsPoint,
    ZoneAnalyticsTotals,
    ZoneSettings,
    ZoneSettingUpdateRequest,
    ZoneSubscriptionSummary,
)
from app.api.deps import (
    get_current_api_admin,
    get_plugin_state,
    require_platform_admin,
    require_plugin,
    require_team_manager,
    require_tenant_owner,
)
from app.api.security import create_api_token
from app.config import get_settings
from app.db import DB_SESSION, session_scope
from app.models import AdminUser, ApiToken, Tenant, TenantResource
from app.models.admin import ROLE_OWNER, ROLE_PLATFORM_ADMIN
from app.models.api_token import KIND_MCP
from app.models.audit import AuditEvent
from app.models.billing import (
    MICRO_USD_PER_USD,
    AiUsageEvent,
    ResellerCharge,
    TenantCredit,
)
from app.models.domain import DOMAIN_VERIFIED
from app.models.plan import Plan
from app.models.tenant import TENANT_ACTIVE, TENANT_PENDING, TENANT_REJECTED, TENANT_SUSPENDED
from app.models.tenant_resource import (
    RESOURCE_TYPE_APP,
    RESOURCE_TYPE_DATABASE,
    RESOURCE_TYPE_DNS_ZONE,
)
from app.modules.analytics.service import AnalyticsService
from app.modules.apps.service import AppsService
from app.modules.auth.service import AuthService, CodeNeeded, LinkGone
from app.modules.billing.credits import CreditService
from app.modules.billing.service import BillingError, BillingService, compute_resale_cents
from app.modules.console.view import aware
from app.modules.deploys.app_settings import without_password
from app.modules.deploys.service import DeploysService
from app.modules.dns.service import DnsService
from app.modules.dns.uses import RecordUses
from app.modules.domains.overview import DomainsOverviewService
from app.modules.domains.service import DomainsService
from app.modules.domains.summaries import domain_summaries, domain_summary
from app.modules.errors.service import ErrorsService
from app.modules.jobs.service import JobError, JobsService
from app.modules.mail.service import MailService, generate_password
from app.modules.plans.service import DEFAULT_PLAN_KEY, PlanInUse, PlanService, describe_changes
from app.modules.plans.team_plan import PlanRefused, PlanTooSmall, TeamPlanService
from app.modules.reseller.ai_service import AiResellerService
from app.modules.reseller.service import ResellerError, ResellerService
from app.modules.reseller.storage_service import StorageService
from app.modules.sso.service import SSOError, SSOService
from app.modules.team.service import TeamError, TeamService
from app.modules.workspaces.references import ServiceReferences, find_references
from app.routes.deps import get_auth_service
from app.services.account_mail import account_was_approved, account_was_refused, new_account_waits
from app.services.api_tokens import ApiTokenService
from app.services.app_logs import MOST_LINES, Period
from app.services.audit import record
from app.services.builder import BuildError
from app.services.cloudflare import CloudflareClient, count_bind_records
from app.services.csv_cells import plain_cell
from app.services.docker_engine import DockerEngineError
from app.services.engine_apps import EngineAppNotFound
from app.services.github_webhook import branch_from_ref, hook_url, push_ref, verify_signature
from app.services.hetzner import (
    DEFAULT_CLOUD_INIT,
    HetznerClient,
    mailcow_cloud_init,
    normalize_server,
)
from app.services.http import ProviderAPIError
from app.services.notifications import TEST_EVENT, NotificationService
from app.services.outbox import Outbox
from app.services.photos import checked_photo
from app.services.plugin_state import PluginStateService
from app.services.project_links import ProjectNotFound, project_id_of, project_slugs
from app.services.quota import QuotaService
from app.services.secrets import decrypt
from app.services.sign_in_limits import SignInLimits, WrongSecret
from app.services.uptime import UptimeService
from app.services.web_address import is_web_address

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["api"])


def _when(at: datetime | None) -> str:
    """With its zone: a browser takes a time without one for its own."""
    return aware(at).isoformat() if at else ""


# Every route of a plugin names it. tests/test_plugin_guards.py fails for a route that is
# neither listed there under a plugin nor under the core.
_ANALYTICS = [Depends(require_plugin("analytics"))]
_ERRORS = [Depends(require_plugin("errors"))]
_UPTIME = [Depends(require_plugin("uptime"))]
_CRON = [Depends(require_plugin("cron"))]
_TEMPLATES = [Depends(require_plugin("templates"))]
_STORAGE = [Depends(require_plugin("storage"))]
_AI = [Depends(require_plugin("ai"))]
_ADDONS = [Depends(require_plugin("addons"))]
# Making, changing or buying: owners and admins only, as in the console.
_STORAGE_WRITE = [*_STORAGE, Depends(require_team_manager)]
_AI_WRITE = [*_AI, Depends(require_team_manager)]
_ADDONS_WRITE = [*_ADDONS, Depends(require_team_manager)]
_USAGE = [Depends(require_plugin("usage"))]
_USAGE_PLATFORM = [Depends(require_plugin("usage", level="platform"))]
# Changing mail is for a team's owners and admins; members look.
_MAIL_WRITE = [Depends(require_team_manager)]

_T = TypeVar("_T")


def _paginate(response: Response, items: list[_T], limit: int, offset: int) -> list[_T]:
    """Opt-in pagination for plain-array list endpoints.

    The body stays a plain array (the console, CLI, and MCP all expect that shape);
    ``X-Total-Count`` carries the pre-slice length. The default limit (500) keeps
    today's behavior effectively unchanged while capping pathological payloads.
    """
    response.headers["X-Total-Count"] = str(len(items))
    return items[offset : offset + limit]


def _provider_summary(name: str, configured: bool, detail: str) -> ProviderSummary:
    return ProviderSummary(
        name=name,
        status="connected" if configured else "not_configured",
        detail=detail,
    )


def _admin_summary(admin: AdminUser) -> AdminSummary:
    return AdminSummary(
        id=admin.id,
        email=admin.email,
        full_name=admin.full_name,
        is_active=admin.is_active,
        tenant_id=admin.tenant_id,
        tenant_slug=admin.tenant.slug if admin.tenant else "",
        tenant_name=admin.tenant.name if admin.tenant else "",
        role=admin.role,
        tenant_status=admin.tenant.status if admin.tenant else "",
    )


def _me_summary(admin: AdminUser) -> MeSummary:
    return MeSummary(
        **_admin_summary(admin).model_dump(),
        photo=admin.photo or "",
        last_login_at=_when(admin.last_login_at),
    )


def _tenant_summary(tenant: Tenant, plan_key: str | None = "") -> TenantSummary:
    # Coerce nullable/absent values to "" — a tenant with no plan (plan_key None)
    # or a legacy row with a null status must not 500 the endpoint on a str-type
    # validation error.
    return TenantSummary(
        id=tenant.id,
        name=tenant.name or "",
        slug=tenant.slug or "",
        is_active=tenant.is_active,
        status=tenant.status or "",
        plan_key=plan_key or "",
    )


def _tenant_resource_summary(resource: TenantResource) -> TenantResourceSummary:
    return TenantResourceSummary(
        id=resource.id,
        tenant_id=resource.tenant_id,
        tenant_slug=resource.tenant.slug if resource.tenant else "",
        tenant_name=resource.tenant.name if resource.tenant else "",
        provider=resource.provider,
        resource_type=resource.resource_type,
        external_id=resource.external_id,
        display_name=resource.display_name,
    )


async def _audit_event_summaries(
    session: AsyncSession, events: list[AuditEvent]
) -> list[AuditEventSummary]:
    """The events with the names of their teams, which are read in one query."""
    # A subquery and not a list of ids: an export can name more teams than SQLite
    # takes parameters.
    rows = await session.execute(
        select(Tenant.id, Tenant.name).where(
            Tenant.id.in_(select(AuditEvent.tenant_id).where(AuditEvent.tenant_id.is_not(None)))
        )
    )
    names: dict[str, str] = {row[0]: row[1] for row in rows}
    return [
        AuditEventSummary(
            actor_email=event.actor_email,
            action=event.action,
            target=event.target,
            details=event.details,
            created_at=_when(event.created_at),
            team=names.get(event.tenant_id or "", ""),
            through=event.through,
        )
        for event in events
    ]


# Liveness/readiness live at the app root (/health, /ready in app/main.py) —
# the /api/v1 copies were divergent duplicates and had no consumers.


@router.get("/status", response_model=StatusResponse)
async def api_status(request: Request) -> StatusResponse:
    """PUBLIC platform status page feed. Liveness of the control plane + configured providers,
    cached 30s so public traffic can't amplify into provider load."""
    from datetime import UTC, datetime

    from app.services.docker_engine import DockerEngine, DockerEngineError

    async def compute() -> dict:
        http = request.app.state.http_client
        cache = request.app.state.cache
        components: list[dict] = [
            {"name": "Control plane API", "status": "operational", "detail": "Responding"}
        ]

        try:
            await DockerEngine(docker_bin=request.state.settings.docker_bin).list_stacks()
            components.append({"name": "Applications", "status": "operational", "detail": "Reachable"})
        except DockerEngineError as exc:
            components.append({"name": "Applications", "status": "degraded", "detail": str(exc)[:120]})

        cloudflare = CloudflareClient.from_settings(http_client=http, cache=cache)
        if cloudflare.is_configured():
            try:
                await cloudflare.list_zones()
                components.append({"name": "DNS", "status": "operational", "detail": "Reachable"})
            except ProviderAPIError as exc:
                components.append({"name": "DNS", "status": "degraded", "detail": str(exc)[:120]})

        settings = request.state.settings
        if settings.openrouter_runtime_key or settings.openrouter_provisioning_key:
            components.append({"name": "AI gateway", "status": "operational", "detail": "Configured"})

        statuses = {c["status"] for c in components}
        overall = "down" if "down" in statuses else "degraded" if "degraded" in statuses else "operational"
        return {"overall": overall, "updated_at": datetime.now(UTC).isoformat(), "components": components}

    data = await request.app.state.cache.get_or_set("status:public", 30, compute)
    return StatusResponse(
        overall=data["overall"],
        updated_at=data["updated_at"],
        components=[StatusComponent(**c) for c in data["components"]],
    )


@router.post("/auth/login", response_model=AuthResponse)
async def api_login(
    request: Request,
    payload: dict[str, str],
    auth_service: AuthService = Depends(get_auth_service),
) -> AuthResponse:
    try:
        admin = await auth_service.sign_in(
            payload.get("email", ""), payload.get("password", ""), payload.get("code", ""),
            SignInLimits.of(request),
        )
    except CodeNeeded as exc:
        # Clients know this word and ask again with `code`.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="2fa_required") from exc
    except WrongSecret as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    token = create_api_token(request.state.settings, admin)
    return AuthResponse(token=token, admin=_admin_summary(admin))


@router.get("/auth/ways", response_model=SignInWays)
async def api_sign_in_ways(session: AsyncSession = DB_SESSION) -> SignInWays:
    """What the sign-in page may offer. Open to everybody."""
    return SignInWays(forgot=await Outbox(session).is_on())


async def _mail_reset_link(email: str) -> None:
    try:
        async with session_scope() as session:
            await AuthService(session).forgot(email)
    except Exception:  # noqa: BLE001 — nobody waits for it, and the answer has gone out
        logger.exception("a link for a new password couldn't be made")


@router.post("/auth/forgot", response_model=Done)
async def api_forgot_password(request: Request, payload: ForgotRequest) -> JSONResponse:
    """Always the same answer, and the work after it: neither the answer nor the time it takes
    tells whether the address has an account."""
    client_host = request.client.host if request.client else "unknown"
    decision = await request.app.state.rate_limiter.check(f"forgot:{client_host}", limit=5, window_seconds=3600)
    work = BackgroundTask(_mail_reset_link, payload.email) if decision.allowed else None
    return JSONResponse({"ok": True}, background=work)


@router.post("/auth/reset", response_model=Done)
async def api_reset_password(
    request: Request, payload: ResetRequest, auth_service: AuthService = Depends(get_auth_service)
) -> Done:
    client_host = request.client.host if request.client else "unknown"
    decision = await request.app.state.rate_limiter.check(f"reset:{client_host}", limit=10, window_seconds=3600)
    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many tries. Wait a while and try again.",
            headers={"Retry-After": str(decision.retry_after_seconds)},
        )
    try:
        await auth_service.reset_password(payload.token, payload.password)
    except LinkGone as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This link doesn't work any more. Ask for a new one."
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return Done()


@router.post("/auth/signup", response_model=AuthResponse)
async def api_signup(
    request: Request,
    payload: SignupRequest,
    session: AsyncSession = DB_SESSION,
) -> AuthResponse:
    """Public self-serve signup — unauthenticated.

    Security invariants enforced here:
    1. `SignupRequest` accepts ONLY email/password/org_name — privilege fields are never in the body.
    2. Rate-limited per client IP (signup_rate_per_hour in a 1-hour window).
    3. Capped by max_pending_tenants (anti-abuse).
    4. Duplicate email → non-distinguishing 200 with empty/non-authenticating token.
    5. The new admin is created with role=owner, status=pending by the service (never from input).
    """
    settings = request.state.settings
    client_host = request.client.host if request.client else "unknown"

    # --- Rate limit: signup_rate_per_hour requests per IP per hour ---
    limiter = request.app.state.rate_limiter
    decision = await limiter.check(
        f"signup:{client_host}",
        limit=settings.signup_rate_per_hour,
        window_seconds=3600,
    )
    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many signup attempts. Try again in {decision.retry_after_seconds}s.",
        )

    # --- Pending-tenant cap: global anti-abuse guard ---
    pending_count = await session.scalar(
        select(func.count()).select_from(Tenant).where(Tenant.status == TENANT_PENDING)
    ) or 0
    if pending_count >= settings.max_pending_tenants:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Signup is temporarily unavailable. Please try again later.",
        )

    # --- Per-IP pending-tenant cap: prevent a single source from filling the global cap ---
    pending_from_ip = await session.scalar(
        select(func.count()).select_from(Tenant).where(
            Tenant.status == TENANT_PENDING,
            Tenant.signup_ip == client_host,
        )
    ) or 0
    if pending_from_ip >= settings.max_pending_tenants_per_ip:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Signup is temporarily unavailable. Please try again later.",
        )

    auth_service = AuthService(session)

    try:
        admin = await auth_service.signup(
            email=payload.email,
            password=payload.password,
            org_name=payload.org_name,
            signup_ip=client_host,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    if admin is None:
        # Duplicate email — non-distinguishing 200 with empty/non-authenticating token.
        return AuthResponse(
            token="",
            admin=AdminSummary(
                id="",
                email="",
                full_name="",
                is_active=False,
                tenant_id="",
                tenant_slug="",
                tenant_name="",
                role="",
            ),
        )

    account = await session.get(Tenant, admin.tenant_id)
    if account is not None:
        await new_account_waits(session, account, admin)
    token = create_api_token(settings, admin)
    return AuthResponse(token=token, admin=_admin_summary(admin))


@router.get("/auth/me", response_model=MeSummary)
async def api_me(current_admin: AdminUser = Depends(get_current_api_admin)) -> MeSummary:
    return _me_summary(current_admin)


@router.patch("/account", response_model=MeSummary)
async def api_account_update(
    request: Request,
    payload: AccountUpdateRequest,
    current_admin: AdminUser = Depends(get_current_api_admin),
    session: AsyncSession = DB_SESSION,
) -> MeSummary:
    """Update the signed-in admin's own name/email. Another email needs the current password."""
    try:
        admin = await AuthService(session).update_profile(
            current_admin, full_name=payload.full_name, email=payload.email,
            current_password=payload.current_password, limits=SignInLimits.of(request),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _me_summary(admin)


@router.put("/account/photo", response_model=MeSummary)
async def api_account_photo(
    payload: PhotoRequest,
    current_admin: AdminUser = Depends(get_current_api_admin),
    session: AsyncSession = DB_SESSION,
) -> MeSummary:
    """Set the signed-in admin's own photo, or remove it with an empty one."""
    try:
        current_admin.photo = checked_photo(payload.photo)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.flush()
    return _me_summary(current_admin)


@router.post("/account/password", response_model=PasswordChangeResponse)
async def api_account_password(
    request: Request,
    payload: PasswordChangeRequest,
    current_admin: AdminUser = Depends(get_current_api_admin),
    session: AsyncSession = DB_SESSION,
) -> PasswordChangeResponse:
    """Change the signed-in admin's own password (verifies the current one). Every other sign-in
    ends; API keys stay."""
    try:
        await AuthService(session).change_password(
            current_admin,
            current_password=payload.current_password,
            new_password=payload.new_password,
            limits=SignInLimits.of(request),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    # Not for an API key: a sign-in asks for the second step, which a key hasn't passed.
    by_sign_in = getattr(request.state, "by_sign_in", False)
    return PasswordChangeResponse(
        token=create_api_token(request.state.settings, current_admin) if by_sign_in else ""
    )


@router.get("/dashboard", response_model=DashboardResponse)
async def api_dashboard(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
    plugins: PluginStateService = Depends(get_plugin_state),
) -> DashboardResponse:
    """What is going on, at a glance."""
    apps_service = AppsService(request)

    domains = []
    mailboxes = []
    zones = []
    providers: list[ProviderSummary] = []

    # Engine apps (git deploys, marketplace installs, imports) are the panel's apps.
    apps = await apps_service.list_installed_for_tenant(session, current_admin.tenant_id)
    providers.append(_provider_summary("Tetra Engine", True, f"{len(apps)} apps"))

    mail_service = MailService(request)
    try:
        domains, mailboxes = await mail_service.load_for_tenant(session, current_admin.tenant_id)
        detail = "Credentials missing"
        if mail_service.client.is_configured():
            detail = f"{len(domains)} domains · {len(mailboxes)} mailboxes"
        providers.append(_provider_summary("Mailcow", mail_service.client.is_configured(), detail))
    except ProviderAPIError as exc:
        providers.append(ProviderSummary(name="Mailcow", status="degraded", detail=str(exc)))

    dns_service = DnsService(request)
    try:
        zones, _records, _selected_zone = await dns_service.load_for_tenant(session, current_admin.tenant_id)
        detail = "Token missing"
        if dns_service.client.is_configured():
            detail = f"{len(zones)} DNS zones"
        providers.append(_provider_summary("Cloudflare", dns_service.client.is_configured(), detail))
    except ProviderAPIError as exc:
        providers.append(ProviderSummary(name="Cloudflare", status="degraded", detail=str(exc)))

    admin_count = await session.scalar(
        select(func.count()).select_from(AdminUser).where(AdminUser.tenant_id == current_admin.tenant_id)
    ) or 0
    unhealthy_apps = sum(1 for a in apps if "unhealthy" in a.status or "exited" in a.status)

    # ── Editorial-dashboard aggregates, all over existing tables ──────────────
    from datetime import UTC, datetime, timedelta

    from app.models import Deployment, UptimeMonitor
    from app.models.deployment import STATUS_READY

    tid = current_admin.tenant_id
    since = datetime.now(UTC) - timedelta(hours=24)
    deploys_24h = await session.scalar(
        select(func.count()).select_from(Deployment).where(
            Deployment.tenant_id == tid, Deployment.created_at >= since
        )
    ) or 0
    deploys_ok_24h = await session.scalar(
        select(func.count()).select_from(Deployment).where(
            Deployment.tenant_id == tid, Deployment.created_at >= since,
            Deployment.status == STATUS_READY,
        )
    ) or 0
    monitors_total = monitors_up = 0
    if await plugins.is_on("uptime", tid):
        monitors_total = await session.scalar(
            select(func.count()).select_from(UptimeMonitor).where(UptimeMonitor.tenant_id == tid)
        ) or 0
        monitors_up = await session.scalar(
            select(func.count()).select_from(UptimeMonitor).where(
                UptimeMonitor.tenant_id == tid, UptimeMonitor.status == "up"
            )
        ) or 0
    recent_rows = (
        await session.scalars(
            select(Deployment)
            .where(Deployment.tenant_id == tid)
            .order_by(Deployment.created_at.desc())
            .limit(6)
        )
    ).all()
    recent_deployments = [
        RecentDeployment(
            id=row.id, project=row.project, ref=row.ref, commit=(row.commit or "")[:7],
            status=row.status, domain=row.domain,
            created_at=_when(row.created_at),
        )
        for row in recent_rows
    ]

    return DashboardResponse(
        providers=providers,
        recent_deployments=recent_deployments,
        metrics=DashboardMetrics(
            projects=len(apps),
            unhealthy_projects=unhealthy_apps,
            mail_domains=len(domains),
            dns_zones=len(zones),
            admins=int(admin_count),
            mailboxes=len(mailboxes),
            deploys_24h=int(deploys_24h),
            deploys_ok_24h=int(deploys_ok_24h),
            monitors_total=int(monitors_total),
            monitors_up=int(monitors_up),
        ),
    )



@router.get("/apps/{project}/analytics", response_model=ProjectAnalytics, dependencies=_ANALYTICS)
async def api_app_analytics(
    project: str,
    period: str = "7d",
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ProjectAnalytics:
    try:
        data = await AnalyticsService(session).get_analytics_for_project(
            current_admin.tenant_id, project, period=period
        )
    except EngineAppNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="App not found.") from exc
    return ProjectAnalytics(**data)


@router.get("/apps/{project}/errors", response_model=ProjectErrors, dependencies=_ERRORS)
async def api_app_errors(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ProjectErrors:
    service = ErrorsService(request)
    try:
        data = await service.get_errors_for_project(
            session, current_admin.tenant_id, project
        )
    except EngineAppNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="App not found.") from exc
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return ProjectErrors(**data)


@router.get(
    "/apps/{project}/errors/{issue_id}/explain", response_model=ErrorDiagnosis, dependencies=_ERRORS
)
async def api_explain_error(
    project: str,
    issue_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ErrorDiagnosis:
    """Diagnose a captured runtime error and suggest fixes (``tetra ai explain-error``).

    Always runs the offline heuristic analyzer; enriches with the Anthropic API when
    ANTHROPIC_API_KEY is configured (best-effort, falls back to the heuristic)."""
    service = ErrorsService(request)
    try:
        result = await service.diagnose_error_for_project(
            session, current_admin.tenant_id, project, issue_id
        )
    except EngineAppNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="App not found.") from exc
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Error not found, or error tracking is not configured for this app.",
        )
    issue, diagnosis = result
    return ErrorDiagnosis(
        issue_id=issue_id,
        title=str(issue.get("title") or ""),
        culprit=str(issue.get("culprit") or ""),
        **diagnosis.to_dict(),
    )


# ── Personal API tokens (self-service, revocable) ──────────────────────────


def _api_token_summary(row: ApiToken) -> ApiTokenSummary:
    return ApiTokenSummary(
        id=row.id,
        name=row.name,
        scope=row.scope,
        prefix=row.prefix,
        created_at=_when(row.created_at),
        last_used_at=_when(row.last_used_at),
        expires_at=_when(row.expires_at),
    )


@router.get("/account/tokens", response_model=list[ApiTokenSummary])
async def api_list_tokens(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[ApiTokenSummary]:
    rows = await ApiTokenService(session).list_for_admin(current_admin)
    return [_api_token_summary(row) for row in rows]


@router.post("/account/tokens", response_model=ApiTokenCreated, status_code=status.HTTP_201_CREATED)
async def api_create_token(
    body: CreateApiTokenRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ApiTokenCreated:
    """Mint a personal API token. The plaintext ``token`` is returned ONCE — store it now."""
    created = await ApiTokenService(session).create(
        admin=current_admin,
        name=body.name,
        scope="read" if body.read_only else "full",
        expires_in_days=body.expires_in_days,
    )
    session.add(AuditEvent(
        actor_email=current_admin.email,
        action="api_token.create",
        target=created.row.prefix,
        details=created.row.name,
    ))
    await session.flush()
    return ApiTokenCreated(**_api_token_summary(created.row).model_dump(), token=created.secret)


@router.delete("/account/tokens/{token_id}")
async def api_revoke_token(
    token_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    revoked = await ApiTokenService(session).revoke(current_admin, token_id)
    if not revoked:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token not found.")
    session.add(AuditEvent(
        actor_email=current_admin.email,
        action="api_token.revoke",
        target=token_id,
        details="",
    ))
    await session.flush()
    return {"ok": True}


def _backup_codes_remaining(admin: AdminUser) -> int:
    if not admin.totp_backup_codes:
        return 0
    try:
        return len(json.loads(admin.totp_backup_codes))
    except (ValueError, TypeError):
        return 0


@router.get("/account/2fa", response_model=TwoFactorStatus)
async def api_two_factor_status(
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> TwoFactorStatus:
    """Whether the caller has TOTP two-factor auth enabled (+ backup codes left)."""
    return TwoFactorStatus(
        enabled=current_admin.totp_enabled,
        backup_codes_remaining=_backup_codes_remaining(current_admin),
    )


@router.post("/account/2fa/setup", response_model=TwoFactorSetupResponse)
async def api_two_factor_setup(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> TwoFactorSetupResponse:
    """Provision a pending TOTP secret + otpauth URI. Not active until enabled."""
    try:
        secret, uri = await AuthService(session).setup_totp(current_admin)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return TwoFactorSetupResponse(secret=secret, otpauth_uri=uri)


@router.post("/account/2fa/enable", response_model=TwoFactorEnableResponse)
async def api_two_factor_enable(
    body: TwoFactorEnableRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> TwoFactorEnableResponse:
    """Activate 2FA after verifying a code. Returns one-time backup codes ONCE."""
    try:
        codes = await AuthService(session).enable_totp(current_admin, body.code)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    session.add(AuditEvent(
        actor_email=current_admin.email, action="account.2fa_enable", target=current_admin.email
    ))
    await session.flush()
    return TwoFactorEnableResponse(backup_codes=codes)


@router.post("/account/2fa/disable", status_code=status.HTTP_204_NO_CONTENT)
async def api_two_factor_disable(
    request: Request,
    body: TwoFactorDisableRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> Response:
    """Turn 2FA off after re-verifying the account password."""
    try:
        await AuthService(session).disable_totp(
            current_admin, password=body.password, limits=SignInLimits.of(request)
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    session.add(AuditEvent(
        actor_email=current_admin.email, action="account.2fa_disable", target=current_admin.email
    ))
    await session.flush()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _notification_summary(channel) -> NotificationChannelSummary:
    return NotificationChannelSummary(
        id=channel.id,
        name=channel.name,
        url=channel.url,
        events=channel.events,
        enabled=channel.enabled,
        created_at=_when(channel.created_at),
        last_delivered_at=_when(channel.last_delivered_at),
        last_status=channel.last_status or "",
    )


@router.get("/account/notifications", response_model=list[NotificationChannelSummary])
async def api_list_notifications(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[NotificationChannelSummary]:
    rows = await NotificationService(session).list_for_tenant(current_admin.tenant_id)
    return [_notification_summary(row) for row in rows]


@router.post(
    "/account/notifications",
    response_model=NotificationChannelCreated,
    status_code=status.HTTP_201_CREATED,
)
async def api_create_notification(
    body: CreateNotificationChannelRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> NotificationChannelCreated:
    """Register an outbound webhook. The signing ``secret`` is returned once."""
    url = body.url.strip()
    if not is_web_address(url):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Enter a full address that starts with http:// or https://."
        )
    channel = await NotificationService(session).create(
        current_admin.tenant_id, name=body.name, url=url, events=body.events
    )
    session.add(AuditEvent(
        actor_email=current_admin.email, action="notification.create", target=channel.name
    ))
    await session.flush()
    return NotificationChannelCreated(
        **_notification_summary(channel).model_dump(), secret=channel.secret
    )


@router.delete("/account/notifications/{channel_id}")
async def api_delete_notification(
    channel_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    deleted = await NotificationService(session).delete(current_admin.tenant_id, channel_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found.")
    session.add(AuditEvent(
        actor_email=current_admin.email, action="notification.delete", target=channel_id
    ))
    await session.flush()
    return {"ok": True}


@router.post("/account/notifications/{channel_id}/test", response_model=NotificationTestResult)
async def api_test_notification(
    channel_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> NotificationTestResult:
    """Send a sample event to verify the endpoint + signature wiring."""
    service = NotificationService(session)
    channel = await service.get(current_admin.tenant_id, channel_id)
    if channel is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found.")
    ok, label = await service.deliver(
        channel, TEST_EVENT, {"message": "Test notification from Tetra Host.", "channel": channel.name}
    )
    return NotificationTestResult(ok=ok, status=label)


def _uptime_summary(monitor, projects: dict[str, str]) -> UptimeMonitorSummary:
    return UptimeMonitorSummary(
        project=projects.get(monitor.project_id or "", ""),
        id=monitor.id,
        name=monitor.name,
        url=monitor.url,
        enabled=monitor.enabled,
        status=monitor.status,
        last_checked_at=_when(monitor.last_checked_at),
        last_latency_ms=monitor.last_latency_ms,
        last_detail=monitor.last_detail or "",
        created_at=_when(monitor.created_at),
    )


@router.get("/account/monitors", response_model=list[UptimeMonitorSummary], dependencies=_UPTIME)
async def api_list_monitors(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[UptimeMonitorSummary]:
    rows = await UptimeService(session).list_for_tenant(current_admin.tenant_id)
    projects = await project_slugs(session, current_admin.tenant_id or "")
    return [_uptime_summary(row, projects) for row in rows]


@router.post(
    "/account/monitors",
    response_model=UptimeMonitorSummary,
    status_code=status.HTTP_201_CREATED,
    dependencies=_UPTIME,
)
async def api_create_monitor(
    body: CreateUptimeMonitorRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> UptimeMonitorSummary:
    url = body.url.strip()
    if not is_web_address(url):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Enter a full address that starts with http:// or https://."
        )
    project_id = await _project_of(session, current_admin, body.project)
    monitor = await UptimeService(session).create(
        current_admin.tenant_id, name=body.name, url=url, project_id=project_id
    )
    session.add(AuditEvent(
        actor_email=current_admin.email, action="monitor.create", target=monitor.name
    ))
    await session.flush()
    return _uptime_summary(monitor, {project_id: body.project} if project_id else {})


@router.delete("/account/monitors/{monitor_id}", dependencies=_UPTIME)
async def api_delete_monitor(
    monitor_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    deleted = await UptimeService(session).delete(current_admin.tenant_id, monitor_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Monitor not found.")
    session.add(AuditEvent(
        actor_email=current_admin.email, action="monitor.delete", target=monitor_id
    ))
    await session.flush()
    return {"ok": True}


@router.post(
    "/account/monitors/{monitor_id}/check", response_model=UptimeMonitorSummary, dependencies=_UPTIME
)
async def api_check_monitor(
    monitor_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> UptimeMonitorSummary:
    """Probe a monitor on demand (also fires alerts on a state transition)."""
    service = UptimeService(session)
    monitor = await service.get(current_admin.tenant_id, monitor_id)
    if monitor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Monitor not found.")
    await service.check_one(monitor)
    projects = await project_slugs(session, current_admin.tenant_id or "")
    return _uptime_summary(monitor, projects)



def _mailbox_change(payload: MailboxEditRequest) -> str:
    """What changed on a mailbox, for the record: never the password itself."""
    parts = []
    if payload.quota_mb is not None:
        parts.append(f"quota {payload.quota_mb}")
    if payload.name is not None:
        parts.append("name")
    if payload.active is not None:
        parts.append("active" if payload.active else "inactive")
    if payload.password is not None:
        parts.append("password")
    return ", ".join(parts)


@router.get("/mail", response_model=MailResponse)
async def api_mail(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailResponse:
    service = MailService(request)
    providers: list[ProviderSummary] = []
    domains = []
    mailboxes = []
    try:
        domains, mailboxes = await service.load_for_tenant(
            session,
            current_admin.tenant_id,
            refresh=request.query_params.get("refresh") == "1",
        )
        detail = "Credentials missing"
        if service.client.is_configured():
            detail = f"{len(domains)} domains · {len(mailboxes)} mailboxes"
        providers.append(_provider_summary("Mailcow", service.client.is_configured(), detail))
    except ProviderAPIError as exc:
        providers.append(ProviderSummary(name="Mailcow", status="degraded", detail=str(exc)))

    return MailResponse(
        providers=providers,
        domains=[MailDomainSummary(**domain.model_dump()) for domain in domains],
        mailboxes=[
            MailboxSummary(**mailbox.model_dump(), percent_used=mailbox.percent_used)
            for mailbox in mailboxes
        ],
    )


@router.post("/mail/domains", response_model=MailDomainCreateResponse, dependencies=_MAIL_WRITE)
async def api_create_mail_domain(
    payload: MailDomainCreateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailDomainCreateResponse:
    project_id = await _project_of(session, current_admin, payload.project)
    service = MailService(request)
    try:
        result = await service.create_domain_for_tenant(
            session, current_admin.tenant_id, payload.domain,
            description=payload.description, quota_mb=payload.quota_mb, project_id=project_id,
        )
        record(session, current_admin, "mail.domain_add", payload.domain)
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return MailDomainCreateResponse(
        domain=result["domain"],
        dkim_name=result["dkim_name"],
        dkim_txt=result["dkim_txt"],
        relay_assigned=result["relay_assigned"],
        dns_zone=result["dns_zone"],
        dns_records=[MailDnsRecordReport(**record) for record in result["dns_records"]],
    )


@router.delete("/mail/domains/{domain}", response_model=ActionResponse, dependencies=_MAIL_WRITE)
async def api_delete_mail_domain(
    domain: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    try:
        await service.delete_domain_for_tenant(session, current_admin.tenant_id, domain)
        record(session, current_admin, "mail.domain_delete", domain)
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return ActionResponse(
        message=f"Mail domain {domain} deleted. DNS records were left in place — "
        "remove MX/SPF/DKIM/DMARC manually if the domain is retired."
    )


@router.post("/mail/mailboxes", response_model=MailboxChanged, dependencies=_MAIL_WRITE)
async def api_create_mailbox(
    payload: MailboxCreateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailboxChanged:
    service = MailService(request)
    made = "" if payload.password else generate_password()
    try:
        username = await service.create_mailbox_for_tenant(
            session, current_admin.tenant_id,
            local_part=payload.local_part, domain=payload.domain,
            password=payload.password or made, name=payload.name, quota_mb=payload.quota_mb,
        )
        record(session, current_admin, "mail.mailbox_add", username)
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return MailboxChanged(message=f"Mailbox {username} created.", username=username, password=made)


@router.patch("/mail/mailboxes/{username}", response_model=MailboxChanged, dependencies=_MAIL_WRITE)
async def api_edit_mailbox(
    username: str,
    payload: MailboxEditRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailboxChanged:
    service = MailService(request)
    if payload.password and len(payload.password) < 8:
        # Said here, not in the request model, whose refusal would echo the password back.
        raise HTTPException(status_code=422, detail="Use at least 8 characters.")
    made = generate_password() if payload.password == "" else ""
    try:
        await service.edit_mailbox_for_tenant(
            session, current_admin.tenant_id, username,
            quota_mb=payload.quota_mb, name=payload.name,
            active=payload.active, password=payload.password or made or None,
        )
        record(session, current_admin, "mail.mailbox_update", username, _mailbox_change(payload))
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return MailboxChanged(message=f"Mailbox {username} updated.", username=username, password=made)


@router.delete("/mail/mailboxes/{username}", response_model=ActionResponse, dependencies=_MAIL_WRITE)
async def api_delete_mailbox(
    username: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    try:
        await service.delete_mailbox_for_tenant(session, current_admin.tenant_id, username)
        record(session, current_admin, "mail.mailbox_delete", username)
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return ActionResponse(message=f"Mailbox {username} deleted.")


# ── App passwords (per-mailbox IMAP/SMTP credentials) ────────────────────────

@router.get(
    "/mail/mailboxes/{username}/app-passwords",
    response_model=list[MailAppPasswordSummary],
)
async def api_list_app_passwords(
    username: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[MailAppPasswordSummary]:
    service = MailService(request)
    try:
        items = await service.list_app_passwords_for_tenant(
            session, current_admin.tenant_id, username
        )
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return [MailAppPasswordSummary(**item.model_dump()) for item in items]


@router.post(
    "/mail/mailboxes/{username}/app-passwords",
    response_model=MailAppPasswordCreateResponse,
    dependencies=_MAIL_WRITE,
)
async def api_create_app_password(
    username: str,
    payload: MailAppPasswordCreateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailAppPasswordCreateResponse:
    service = MailService(request)
    try:
        result = await service.create_app_password_for_tenant(
            session, current_admin.tenant_id, username, app_name=payload.app_name
        )
        record(session, current_admin, "mail.app_password_add", username, payload.app_name)
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return MailAppPasswordCreateResponse(**result)


@router.delete(
    "/mail/mailboxes/{username}/app-passwords/{app_passwd_id}",
    response_model=ActionResponse,
    dependencies=_MAIL_WRITE,
)
async def api_delete_app_password(
    username: str,
    app_passwd_id: int,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    try:
        await service.delete_app_password_for_tenant(
            session, current_admin.tenant_id, username, app_passwd_id
        )
        record(session, current_admin, "mail.app_password_delete", username)
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return ActionResponse(message="App password deleted.")


# ── Quarantine (held spam / rejected mail) ───────────────────────────────────

@router.get("/mail/quarantine", response_model=list[MailQuarantineItem])
async def api_list_quarantine(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    domain: str | None = Query(None, description="Only messages held for this domain."),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[MailQuarantineItem]:
    service = MailService(request)
    try:
        items = await service.list_quarantine_for_tenant(session, current_admin.tenant_id)
        if domain:
            suffix = f"@{domain.strip().lower()}"
            items = [item for item in items if item.rcpt.lower().endswith(suffix)]
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    payload = [MailQuarantineItem(**item.model_dump()) for item in items]
    return _paginate(response, payload, limit, offset)


@router.post("/mail/quarantine/actions", response_model=ActionResponse, dependencies=_MAIL_WRITE)
async def api_quarantine_action(
    payload: MailQuarantineActionRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    try:
        domains = await service.act_on_quarantine_for_tenant(
            session, current_admin.tenant_id, ids=payload.ids, action=payload.action
        )
        action = "mail.held_release" if payload.action == "release" else f"mail.held_{payload.action}"
        record(session, current_admin, action, ", ".join(domains), f"{len(payload.ids)} held")
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return ActionResponse(message=f"Quarantine: {payload.action} applied to {len(payload.ids)} item(s).")


@router.post("/mail/quarantine/delete", response_model=ActionResponse, dependencies=_MAIL_WRITE)
async def api_quarantine_delete(
    payload: MailQuarantineDeleteRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    try:
        domains = await service.delete_quarantine_for_tenant(
            session, current_admin.tenant_id, ids=payload.ids
        )
        record(session, current_admin, "mail.held_delete", ", ".join(domains), f"{len(payload.ids)} held")
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return ActionResponse(message=f"Quarantine: deleted {len(payload.ids)} item(s).")


@router.get("/mail/aliases", response_model=list[MailAliasSummary])
async def api_mail_aliases(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[MailAliasSummary]:
    service = MailService(request)
    try:
        aliases = await service.aliases_for_tenant(
            session, current_admin.tenant_id,
            refresh=request.query_params.get("refresh") == "1",
        )
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    items = [MailAliasSummary(**alias.model_dump()) for alias in aliases]
    return _paginate(response, items, limit, offset)


@router.post("/mail/aliases", response_model=ActionResponse, dependencies=_MAIL_WRITE)
async def api_create_mail_alias(
    payload: MailAliasCreateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    try:
        await service.create_alias_for_tenant(
            session, current_admin.tenant_id, address=payload.address, goto=payload.goto
        )
        record(session, current_admin, "mail.alias_add", payload.address)
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return ActionResponse(message=f"Alias {payload.address} → {payload.goto} created.")


@router.delete("/mail/aliases/{alias_id}", response_model=ActionResponse, dependencies=_MAIL_WRITE)
async def api_delete_mail_alias(
    alias_id: int,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ActionResponse:
    service = MailService(request)
    try:
        address = await service.delete_alias_for_tenant(session, current_admin.tenant_id, alias_id)
        record(session, current_admin, "mail.alias_delete", address)
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return ActionResponse(message=f"Alias {alias_id} deleted.")


@router.get("/mail/domains/{domain}/dkim", response_model=MailDkimResponse)
async def api_mail_dkim(
    domain: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MailDkimResponse:
    service = MailService(request)
    try:
        dkim = await service.dkim_for_tenant(session, current_admin.tenant_id, domain)
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return MailDkimResponse(**dkim)


@router.get("/mail/relayhosts", response_model=list[MailRelayhostSummary])
async def api_list_mail_relayhosts(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _: AdminUser = Depends(require_platform_admin),
) -> list[MailRelayhostSummary]:
    service = MailService(request)
    try:
        hosts = await service.list_relayhosts()
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    items = [MailRelayhostSummary(**host) for host in hosts]
    return _paginate(response, items, limit, offset)


@router.post("/mail/relayhosts", response_model=MailRelayhostCreateResponse)
async def api_create_mail_relayhost(
    payload: MailRelayhostCreateRequest,
    request: Request,
    _: AdminUser = Depends(require_platform_admin),
) -> MailRelayhostCreateResponse:
    """ESP relay credentials are a platform secret — platform admins only."""
    service = MailService(request)
    try:
        relayhost_id = await service.create_relayhost(
            hostname=payload.hostname, username=payload.username, password=payload.password
        )
    except ProviderAPIError as exc:
        raise HTTPException(
            status_code=exc.status_code or status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return MailRelayhostCreateResponse(relayhost_id=relayhost_id)


@router.get("/dns", response_model=DNSResponse)
async def api_dns(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DNSResponse:
    service = DnsService(request)
    zone_id = request.query_params.get("zone")
    providers: list[ProviderSummary] = []
    zones = []
    records = []
    selected_zone = ""
    try:
        zones, records, selected_zone = await service.load_for_tenant(
            session,
            current_admin.tenant_id,
            zone_id=zone_id,
            refresh=request.query_params.get("refresh") == "1",
        )
        detail = "Token missing"
        if service.client.is_configured():
            detail = f"{len(zones)} DNS zones"
        providers.append(_provider_summary("Cloudflare", service.client.is_configured(), detail))
    except ProviderAPIError as exc:
        providers.append(ProviderSummary(name="Cloudflare", status="degraded", detail=str(exc)))

    selected_zone = selected_zone or (zones[0].id if zones else "")
    uses = await RecordUses(request, session, current_admin.tenant_id).of(records) if records else {}
    return DNSResponse(
        providers=providers,
        selected_zone=selected_zone,
        zones=[DNSZoneSummary(**zone.model_dump()) for zone in zones],
        records=[
            DNSRecordSummary(
                **record.model_dump(),
                use=DNSRecordUse(**asdict(uses[record.id])) if record.id in uses else None,
            )
            for record in records
        ],
    )


@router.post("/dns/zones/{zone_id}/records", response_model=ActionResponse)
async def api_create_dns_record(
    zone_id: str,
    payload: DNSRecordCreateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        await service.create_record_for_tenant(
            session,
            current_admin.tenant_id,
            zone_id,
            record_type=payload.type,
            name=payload.name,
            content=payload.content,
            ttl=payload.ttl,
            proxied=payload.proxied,
            priority=payload.priority,
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(session, current_admin, "dns.record_add", zone_id, f"{payload.type} {payload.name}")
    return ActionResponse(message="DNS record created.")


@router.put(
    "/dns/zones/{zone_id}/records/{record_id}", response_model=ActionResponse
)
async def api_update_dns_record(
    zone_id: str,
    record_id: str,
    payload: DNSRecordUpdateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        await service.update_record_for_tenant(
            session,
            current_admin.tenant_id,
            zone_id,
            record_id,
            record_type=payload.type,
            name=payload.name,
            content=payload.content,
            ttl=payload.ttl,
            proxied=payload.proxied,
            priority=payload.priority,
            was=payload.was.model_dump() if payload.was else None,
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(session, current_admin, "dns.record_change", zone_id, f"{payload.type} {payload.name}")
    return ActionResponse(message="DNS record updated.")


@router.delete(
    "/dns/zones/{zone_id}/records/{record_id}", response_model=ActionResponse
)
async def api_delete_dns_record(
    zone_id: str,
    record_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        label = await service.label_of(session, current_admin.tenant_id, zone_id, record_id)
        await service.delete_record_for_tenant(session, current_admin.tenant_id, zone_id, record_id)
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(session, current_admin, "dns.record_delete", zone_id, label)
    return ActionResponse(message="DNS record deleted.")


@router.get("/dns/zones/{zone_id}/settings", response_model=ZoneSettings)
async def api_zone_settings(
    zone_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ZoneSettings:
    service = DnsService(request)
    try:
        settings = await service.get_zone_settings_for_tenant(session, current_admin.tenant_id, zone_id)
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return ZoneSettings(
        ssl=str(settings.get("ssl", "")),
        always_use_https=str(settings.get("always_use_https", "")),
        development_mode=str(settings.get("development_mode", "")),
        security_level=str(settings.get("security_level", "")),
        dnssec=str(settings.get("dnssec", "")),
    )


@router.patch("/dns/zones/{zone_id}/settings", response_model=ActionResponse)
async def api_update_zone_setting(
    zone_id: str,
    payload: ZoneSettingUpdateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        await service.update_zone_setting_for_tenant(
            session, current_admin.tenant_id, zone_id, payload.setting, payload.value
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(session, current_admin, "dns.setting", zone_id, f"{payload.setting}: {payload.value}")
    return ActionResponse(message=f"{payload.setting} updated.")


@router.patch("/dns/zones/{zone_id}/dnssec", response_model=ActionResponse)
async def api_update_dnssec(
    zone_id: str,
    payload: DnssecUpdateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        await service.update_dnssec_for_tenant(session, current_admin.tenant_id, zone_id, payload.status)
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(session, current_admin, "dns.dnssec", zone_id, payload.status)
    return ActionResponse(message="DNSSEC updated.")


@router.post("/dns/zones/{zone_id}/purge", response_model=ActionResponse)
async def api_purge_cache(
    zone_id: str,
    payload: CachePurgeRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        await service.purge_cache_for_tenant(
            session, current_admin.tenant_id, zone_id, everything=payload.everything, files=payload.files
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    purged = "everything" if payload.everything or not payload.files else f"{len(payload.files)} files"
    await service.note(session, current_admin, "dns.purge", zone_id, purged)
    return ActionResponse(message="Cache purge requested.")


@router.get("/dns/zones/{zone_id}/analytics", response_model=ZoneAnalytics)
async def api_zone_analytics(
    zone_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ZoneAnalytics:
    service = DnsService(request)
    try:
        days = int(request.query_params.get("days", "7"))
    except ValueError:
        days = 7
    try:
        data = await service.get_zone_analytics_for_tenant(
            session, current_admin.tenant_id, zone_id, days=days
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return ZoneAnalytics(
        zone_id=zone_id,
        since=str(data.get("since", "")),
        until=str(data.get("until", "")),
        points=[ZoneAnalyticsPoint(**point) for point in data.get("points", [])],
        totals=ZoneAnalyticsTotals(**data.get("totals", {})),
    )


@router.get("/dns/zones/{zone_id}/export", response_model=DnsExportResponse)
async def api_export_dns_records(
    zone_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DnsExportResponse:
    service = DnsService(request)
    try:
        bind = await service.export_records_for_tenant(session, current_admin.tenant_id, zone_id)
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return DnsExportResponse(zone_id=zone_id, bind=bind, record_count=count_bind_records(bind))


@router.post("/dns/zones/{zone_id}/import", response_model=ActionResponse)
async def api_import_dns_records(
    zone_id: str,
    payload: DnsImportRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    if not payload.bind.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No zone file provided.")
    try:
        result = await service.import_records_for_tenant(
            session, current_admin.tenant_id, zone_id, payload.bind
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(
        session, current_admin, "dns.import", zone_id, f"{count_bind_records(payload.bind)} records"
    )
    recs_added = ((result.get("result") or {}).get("recs_added")) if isinstance(result, dict) else None
    message = f"Imported {recs_added} records." if recs_added is not None else "DNS records imported."
    return ActionResponse(message=message)


def _engine_exc_to_http(exc: Exception) -> HTTPException:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None) or status.HTTP_502_BAD_GATEWAY
    return HTTPException(status_code=int(code), detail=str(exc))


@router.get("/apps/catalog", response_model=list[AppTemplateSummary], dependencies=_TEMPLATES)
async def api_apps_catalog(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[AppTemplateSummary]:
    service = AppsService(request)
    try:
        templates = await service.list_catalog(
            search=request.query_params.get("search"),
            category=request.query_params.get("category"),
        )
    except (ProviderAPIError, DockerEngineError) as exc:
        raise _engine_exc_to_http(exc) from exc
    items = [
        AppTemplateSummary(
            slug=t.slug, name=t.name, description=t.description,
            category=t.category, tags=t.tags, logo=t.logo, port=t.port,
        )
        for t in templates
    ]
    return _paginate(response, items, limit, offset)


@router.get("/apps", response_model=list[InstalledAppSummary])
async def api_apps_installed(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[InstalledAppSummary]:
    service = AppsService(request)
    apps = await service.list_installed_for_tenant(session, current_admin.tenant_id)
    items = [InstalledAppSummary(**app.model_dump()) for app in apps]
    return _paginate(response, items, limit, offset)


@router.post("/apps/install", response_model=AppActionResponse, dependencies=_TEMPLATES)
async def api_apps_install(
    payload: AppInstallRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> AppActionResponse:
    service = AppsService(request)
    try:
        result = await service.install_for_tenant(
            session, current_admin.tenant_id, slug=payload.slug, name=payload.name,
            domain=payload.domain, environment_id=payload.environment_id,
        )
    except (ProviderAPIError, DockerEngineError) as exc:
        raise _engine_exc_to_http(exc) from exc
    record(session, current_admin, "app.install", str(result.get("project", "")), payload.slug)
    return AppActionResponse(
        message="App installed.",
        project=str(result.get("project", "")),
        domain=str(result.get("domain", "")),
    )


@router.post("/apps/{project}/start", response_model=AppActionResponse)
async def api_apps_start(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> AppActionResponse:
    service = AppsService(request)
    try:
        await service.control_for_tenant(session, current_admin.tenant_id, project, "start")
    except (ProviderAPIError, DockerEngineError) as exc:
        raise _engine_exc_to_http(exc) from exc
    record(session, current_admin, "app.start", project)
    return AppActionResponse(message="App started.", project=project)


@router.post("/apps/{project}/stop", response_model=AppActionResponse)
async def api_apps_stop(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> AppActionResponse:
    service = AppsService(request)
    try:
        await service.control_for_tenant(session, current_admin.tenant_id, project, "stop")
    except (ProviderAPIError, DockerEngineError) as exc:
        raise _engine_exc_to_http(exc) from exc
    record(session, current_admin, "app.stop", project)
    return AppActionResponse(message="App stopped.", project=project)


@router.post("/apps/{project}/restart", response_model=AppActionResponse)
async def api_apps_restart(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> AppActionResponse:
    service = AppsService(request)
    try:
        await service.control_for_tenant(session, current_admin.tenant_id, project, "restart")
    except (ProviderAPIError, DockerEngineError) as exc:
        raise _engine_exc_to_http(exc) from exc
    record(session, current_admin, "app.restart", project)
    return AppActionResponse(message="App restarted.", project=project)


@router.get("/apps/{project}/volumes", response_model=AppVolumesResponse)
async def api_apps_volumes(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AppVolumesResponse:
    """The app's volumes and bind mounts: service, volume name and container path."""
    service = AppsService(request)
    try:
        mounts = await service.volumes_for_tenant(session, current_admin.tenant_id, project)
    except (ProviderAPIError, DockerEngineError) as exc:
        raise _engine_exc_to_http(exc) from exc
    return AppVolumesResponse(project=project, mounts=[AppMount(**m) for m in mounts])


@router.delete("/apps/{project}", response_model=AppActionResponse)
async def api_apps_remove(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> AppActionResponse:
    service = AppsService(request)
    volumes = request.query_params.get("volumes") in {"1", "true", "yes"}
    try:
        await service.remove_for_tenant(session, current_admin.tenant_id, project, volumes=volumes)
    except (ProviderAPIError, DockerEngineError) as exc:
        raise _engine_exc_to_http(exc) from exc
    record(session, current_admin, "app.remove", project, "with its data" if volumes else "")
    return AppActionResponse(message="App removed.", project=project)


@router.get("/apps/{project}/logs")
async def api_apps_logs(
    project: str,
    request: Request,
    lines: int = Query(200, ge=1, le=MOST_LINES),
    period: Period | None = None,
    times: bool = False,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, str]:
    """The newest ``lines`` of each container. ``period`` leaves out older ones, ``times`` adds when."""
    service = AppsService(request)
    try:
        logs = await service.logs_for_tenant(
            session, current_admin.tenant_id, project, tail=lines, since=period or "", timestamps=times
        )
    except (ProviderAPIError, DockerEngineError) as exc:
        raise _engine_exc_to_http(exc) from exc
    return {"logs": logs}


@router.get("/apps/{project}/compute", response_model=AppComputeResponse)
async def api_apps_compute(
    project: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AppComputeResponse:
    """Live per-container CPU/mem/net snapshot for a tenant's app (Vercel-style compute)."""
    service = AppsService(request)
    try:
        samples = await service.compute_for_tenant(session, current_admin.tenant_id, project)
    except (ProviderAPIError, DockerEngineError) as exc:
        raise _engine_exc_to_http(exc) from exc
    out = [
        AppComputeSample(
            name=s.name, cpu_percent=s.cpu_percent, mem_used_mb=s.mem_used_mb,
            mem_limit_mb=s.mem_limit_mb, mem_percent=s.mem_percent,
            net_rx_mb=s.net_rx_mb, net_tx_mb=s.net_tx_mb, pids=s.pids,
        )
        for s in samples
    ]
    return AppComputeResponse(
        project=project,
        samples=out,
        cpu_percent=round(sum(s.cpu_percent for s in out), 2),
        mem_used_mb=round(sum(s.mem_used_mb for s in out), 2),
    )


def _deployment_status(deployment) -> DeploymentStatus:
    return DeploymentStatus(
        id=deployment.id, project=deployment.project, status=deployment.status,
        source="app" if deployment.builder == "app" else "git",
        git_url=without_password(deployment.git_url), ref=deployment.ref, builder=deployment.builder,
        image=deployment.image, commit=deployment.commit, port=deployment.port,
        domain=deployment.domain, log=deployment.log, error=deployment.error,
        created_at=_when(deployment.created_at),
        kind=deployment.kind, commit_message=deployment.commit_message,
        commit_author=deployment.commit_author, started_by=deployment.started_by,
        steps=deployment.steps or [],
        live_at=_when(deployment.live_at),
    )


@router.post("/deploys/git", response_model=DeployStartResponse)
async def api_deploy_git(
    payload: GitDeployRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DeployStartResponse:
    service = DeploysService(request)
    try:
        deployment_id = await service.start_deploy_for_tenant(
            current_admin.tenant_id,
            git_url=payload.git_url, ref=payload.ref, name=payload.name, port=payload.port,
            environment_id=payload.environment_id, started_by=current_admin.full_name,
        )
    except (ProviderAPIError, DockerEngineError, BuildError) as exc:
        raise _engine_exc_to_http(exc) from exc
    return DeployStartResponse(deployment_id=deployment_id)


@router.get("/deploys", response_model=list[DeploymentStatus])
async def api_list_deploys(
    request: Request,
    response: Response,
    limit: int = Query(20, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    project: str | None = Query(None, description="The stack name of an app."),
    environment: str | None = Query(None, description="The id of an environment."),
    since: datetime | None = Query(None, description="Started at this time or later."),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[DeploymentStatus]:
    """Newest first. ``X-Total-Count`` says how many there are in all."""
    deployments, total = await DeploysService(request).page_of_deployments(
        session, current_admin.tenant_id, project=project, environment_id=environment, since=since,
        limit=limit, offset=offset,
    )
    response.headers["X-Total-Count"] = str(total)
    return [_deployment_status(deployment) for deployment in deployments]


@router.get("/deploys/{deployment_id}", response_model=DeploymentStatus)
async def api_deploy_status(
    deployment_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DeploymentStatus:
    service = DeploysService(request)
    deployment = await service.get_deployment_for_tenant(session, current_admin.tenant_id, deployment_id)
    if deployment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")
    return _deployment_status(deployment)


@router.get("/deploys/{deployment_id}/explain", response_model=BuildDiagnosis)
async def api_explain_deploy(
    deployment_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> BuildDiagnosis:
    """Diagnose why a deployment's build/run turned out the way it did.

    Always runs the offline heuristic analyzer; enriches with the Anthropic API when
    ANTHROPIC_API_KEY is configured (best-effort, falls back to the heuristic)."""
    service = DeploysService(request)
    deployment = await service.get_deployment_for_tenant(
        session, current_admin.tenant_id, deployment_id
    )
    if deployment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")
    diagnosis = await service.diagnose_deployment(deployment)
    return BuildDiagnosis(
        deployment_id=deployment_id,
        status=deployment.status,
        **diagnosis.to_dict(),
    )


@router.get("/deploys/{deployment_id}/logs/stream")
async def api_stream_deploy_logs(
    deployment_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> StreamingResponse:
    """Live SSE build-log stream for a native (Tetra Engine) deployment.

    Validates tenant access up front (the request DB session is not safely usable
    inside the long-lived generator), then streams status/log/done events.
    """
    service = DeploysService(request)
    deployment = await service.get_deployment_for_tenant(session, current_admin.tenant_id, deployment_id)
    if deployment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")
    return StreamingResponse(
        service.stream_logs(current_admin.tenant_id, deployment_id, request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/deploys/{deployment_id}/rollback", response_model=DeployStartResponse)
async def api_rollback_deploy(
    deployment_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DeployStartResponse:
    """Instant rollback: redeploy a prior successful deployment's image (no rebuild)."""
    service = DeploysService(request)
    try:
        new_id = await service.rollback_for_tenant(
            current_admin.tenant_id, deployment_id, started_by=current_admin.full_name
        )
    except (ProviderAPIError, DockerEngineError, BuildError) as exc:
        raise _engine_exc_to_http(exc) from exc
    return DeployStartResponse(deployment_id=new_id)


@router.post("/deploys/{deployment_id}/cancel", response_model=DeployStartResponse)
async def api_cancel_deploy(
    deployment_id: str,
    request: Request,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DeployStartResponse:
    """Cancel a queued or building deploy; the app keeps running its current version."""
    service = DeploysService(request)
    try:
        status = await service.cancel_for_tenant(current_admin.tenant_id, deployment_id)
    except (ProviderAPIError, DockerEngineError, BuildError) as exc:
        raise _engine_exc_to_http(exc) from exc
    return DeployStartResponse(deployment_id=deployment_id, status=status)


# ── Own infrastructure (Hetzner Cloud, platform-admin only) ───────────────
# Mailcow recommends >= 6GB RAM; a dedicated mail host defaults to an 8GB box.
MAIL_HOST_SERVER_TYPE = "cx32"


def _hetzner(request: Request) -> HetznerClient:
    return HetznerClient.from_settings(
        http_client=request.app.state.http_client, cache=request.app.state.cache
    )


def _infra_summary(server) -> InfraServerSummary:
    return InfraServerSummary(
        id=server.id, name=server.name, status=server.status, server_type=server.server_type,
        ipv4=server.ipv4, location=server.location, created=server.created,
    )


@router.get("/infra/servers", response_model=list[InfraServerSummary])
async def api_infra_servers(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _: AdminUser = Depends(require_platform_admin),
) -> list[InfraServerSummary]:
    client = _hetzner(request)
    if not client.is_configured():
        return _paginate(response, [], limit, offset)
    try:
        servers = await client.list_servers()
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return _paginate(response, [_infra_summary(s) for s in servers], limit, offset)


@router.post("/infra/servers", response_model=InfraServerCreated)
async def api_infra_provision(
    payload: InfraServerCreateRequest,
    request: Request,
    _: AdminUser = Depends(require_platform_admin),
) -> InfraServerCreated:
    """Provision a Hetzner server (billable!) with a cloud-init bootstrap.

    ``role="docker"`` (default) brings up bare Docker; ``role="mail"`` stands up a
    dedicated Mailcow host (requires ``mail_hostname``, defaults to an 8GB box) —
    the automated form of ``scripts/install-mailcow.sh``.

    cloud-init is fire-and-forget: the returned action covers VM creation only; the
    bootstrap (Docker, or the ~15-min Mailcow install) continues after boot and must
    be confirmed before use. For mail, then create an API key in the Mailcow UI and
    set ``MAILCOW_URL`` / ``MAILCOW_API_KEY`` to activate the mail surface.
    """
    settings = get_settings()
    if not settings.enable_provider_actions:
        raise HTTPException(status_code=403, detail="Provider actions are disabled.")
    client = _hetzner(request)
    if not client.is_configured():
        raise HTTPException(status_code=503, detail="Hetzner is not configured (HETZNER_API_TOKEN).")
    role = (payload.role or "docker").strip().lower()
    if role not in {"docker", "mail"}:
        raise HTTPException(status_code=422, detail="role must be 'docker' or 'mail'.")
    if role == "mail":
        mail_hostname = payload.mail_hostname.strip().lower()
        # Mailcow needs a real FQDN (MX target) and >= 6GB RAM — default to an 8GB box.
        if not mail_hostname or mail_hostname.count(".") < 2:
            raise HTTPException(
                status_code=422,
                detail="role 'mail' requires a FQDN mail_hostname like mail.example.com.",
            )
        user_data = mailcow_cloud_init(mail_hostname)
        default_server_type = MAIL_HOST_SERVER_TYPE
    else:
        user_data = DEFAULT_CLOUD_INIT
        default_server_type = settings.hetzner_server_type
    try:
        result = await client.create_server(
            name=payload.name.strip(),
            server_type=payload.server_type or default_server_type,
            image=payload.image or settings.hetzner_image,
            location=payload.location or settings.hetzner_location,
            user_data=user_data,
            labels={"managed-by": "tetra", "role": role},
        )
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    server_item = result.get("server") or {}
    action = result.get("action") or {}
    action_status = str(action.get("status") or "")
    if action.get("id"):
        action_status = await client.wait_action(int(action["id"]), max_seconds=120.0)
    return InfraServerCreated(
        server=_infra_summary(normalize_server(server_item)),
        action_status=action_status,
        root_password=str(result.get("root_password") or ""),
    )


@router.delete("/infra/servers/{server_id}")
async def api_infra_destroy(
    server_id: int,
    request: Request,
    _: AdminUser = Depends(require_platform_admin),
) -> dict[str, bool]:
    if not get_settings().enable_provider_actions:
        raise HTTPException(status_code=403, detail="Provider actions are disabled.")
    client = _hetzner(request)
    if not client.is_configured():
        raise HTTPException(status_code=503, detail="Hetzner is not configured (HETZNER_API_TOKEN).")
    try:
        await client.delete_server(server_id)
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return {"ok": True}


# ── Custom domains (verified via DNS TXT; routed at the edge) ──────────────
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
        raise _engine_exc_to_http(exc) from exc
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
    return await domain_summaries(request, _paginate(response, domains, limit, offset))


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
        raise _engine_exc_to_http(exc) from exc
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
        raise _engine_exc_to_http(exc) from exc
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


def _env_summary(row) -> AppEnvVarSummary:
    """Mask secret values on read; non-secret values are returned decrypted. The
    references a value makes are listed either way (they name services, not secrets)."""
    value = decrypt(row.value)
    return AppEnvVarSummary(
        key=row.key,
        value="••••••" if row.is_secret else value,
        is_secret=row.is_secret,
        is_build_time=row.is_build_time,
        references=[str(ref) for ref in find_references(value)],
    )


@router.get("/deploys/{project}/env", response_model=list[AppEnvVarSummary])
async def api_list_deploy_env(
    project: str,
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[AppEnvVarSummary]:
    service = DeploysService(request)
    rows = await service.list_env_for_tenant(session, current_admin.tenant_id, project)
    return _paginate(response, [_env_summary(row) for row in rows], limit, offset)


@router.post("/deploys/{project}/env", response_model=list[AppEnvVarSummary])
async def api_set_deploy_env(
    project: str,
    payload: AppEnvVarRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[AppEnvVarSummary]:
    key = payload.key.strip()
    if not key:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Env var key is required.")
    service = DeploysService(request)
    try:
        await service.set_env_for_tenant(
            session, current_admin.tenant_id, project,
            key=key, value=payload.value, is_secret=payload.is_secret,
            is_build_time=payload.is_build_time,
        )
    except DockerEngineError as exc:
        raise _engine_exc_to_http(exc) from exc
    rows = await service.list_env_for_tenant(session, current_admin.tenant_id, project)
    return [_env_summary(row) for row in rows]


@router.get("/deploys/{project}/references", response_model=list[ServiceReferenceTarget])
async def api_deploy_references(
    project: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[ServiceReferenceTarget]:
    """Services in the app's environment that its variables can reference as
    ``${{service.field}}`` (filled in at deploy time)."""
    targets = await ServiceReferences(session).available(current_admin.tenant_id, project)
    return [
        ServiceReferenceTarget(
            service=t.service, kind=t.kind, engine=t.engine, fields=list(t.fields)
        )
        for t in targets
    ]


@router.delete("/deploys/{project}/env/{key}")
async def api_delete_deploy_env(
    project: str,
    key: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    service = DeploysService(request)
    removed = await service.delete_env_for_tenant(session, current_admin.tenant_id, project, key)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Env var not found.")
    return {"ok": True}


# ── GitHub push-to-deploy webhooks ─────────────────────────────────────────
# NB: management routes live under /deploy-hooks (not /deploys/hooks) so they are not
# shadowed by the GET /deploys/{deployment_id} catch-all declared earlier.
@router.post("/deploy-hooks", response_model=DeployHookCreated)
async def api_create_deploy_hook(
    payload: DeployHookRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DeployHookCreated:
    service = DeploysService(request)
    try:
        hook, secret = await service.create_hook_for_tenant(
            session, current_admin.tenant_id, payload.project,
            git_url=payload.git_url, ref=payload.ref, port=payload.port, previews=payload.previews,
        )
    except DockerEngineError as exc:
        raise _engine_exc_to_http(exc) from exc
    return DeployHookCreated(
        id=hook.id, project=hook.project, ref=hook.ref, secret=secret,
        url=hook_url(hook.id),
    )


@router.get("/deploy-hooks", response_model=list[DeployHookSummary])
async def api_list_deploy_hooks(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[DeployHookSummary]:
    service = DeploysService(request)
    hooks = await service.list_hooks_for_tenant(session, current_admin.tenant_id)
    items = [
        DeployHookSummary(
            id=h.id, project=h.project, git_url=h.git_url, ref=h.ref, port=h.port,
            enabled=h.enabled, previews=h.previews,
        )
        for h in hooks
    ]
    return _paginate(response, items, limit, offset)


@router.delete("/deploy-hooks/{hook_id}")
async def api_delete_deploy_hook(
    hook_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    service = DeploysService(request)
    removed = await service.delete_hook_for_tenant(session, current_admin.tenant_id, hook_id)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found.")
    return {"ok": True}


@router.post("/webhooks/github/{hook_id}")
async def api_github_webhook(
    hook_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
) -> JSONResponse:
    """Unauthenticated GitHub webhook receiver — authenticity is proven by the HMAC
    signature, not a session. A push to the hook's branch redeploys its app."""
    service = DeploysService(request)
    hook = await service.get_hook(session, hook_id)
    if hook is None or not hook.enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Webhook not found.")

    body = await request.body()
    secret = decrypt(hook.secret)
    if not verify_signature(secret, body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature.")

    event = request.headers.get("X-GitHub-Event", "")
    if event == "ping":
        return JSONResponse(status_code=200, content={"ok": True, "pong": True})
    if event not in {"push", "delete"}:
        return JSONResponse(status_code=200, content={"ok": True, "ignored": True, "event": event})

    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON.") from exc

    # Branch deleted → tear down its preview (GitHub sends both a `delete` event and a
    # `push` with deleted=true; teardown is idempotent so handling both is safe).
    if event == "delete":
        if payload.get("ref_type") != "branch" or not hook.previews:
            return JSONResponse(status_code=200, content={"ok": True, "ignored": True})
        removed = await service.teardown_preview_for_branch(
            hook.tenant_id, hook.project, str(payload.get("ref") or "")
        )
        return JSONResponse(status_code=200, content={"ok": True, "preview_removed": removed})

    branch = branch_from_ref(push_ref(payload))
    if not branch:  # tag pushes and malformed refs
        return JSONResponse(status_code=200, content={"ok": True, "ignored": True})
    # Only an active team can put something on the server. What it takes off is handled as before.
    team = await session.get(Tenant, hook.tenant_id) if hook.tenant_id else None
    if hook.tenant_id and not payload.get("deleted") and not (team and team.is_active):
        return JSONResponse(
            status_code=200, content={"ok": True, "ignored": True, "reason": "The team isn't active."}
        )

    if branch == hook.ref:
        if payload.get("deleted"):
            return JSONResponse(status_code=200, content={"ok": True, "ignored": True})
        try:
            deployment_id = await service.redeploy_for_tenant(
                hook.tenant_id, git_url=hook.git_url, ref=hook.ref,
                project=hook.project, port=hook.port,
            )
        except (ProviderAPIError, DockerEngineError, BuildError) as exc:
            raise _engine_exc_to_http(exc) from exc
        return JSONResponse(status_code=202, content={"ok": True, "deployment_id": deployment_id})

    # Non-production branch → preview environment (when enabled on the hook).
    if not hook.previews:
        return JSONResponse(
            status_code=200,
            content={"ok": True, "ignored": True, "reason": f"branch '{branch}' != '{hook.ref}'"},
        )
    if payload.get("deleted"):
        removed = await service.teardown_preview_for_branch(hook.tenant_id, hook.project, branch)
        return JSONResponse(status_code=200, content={"ok": True, "preview_removed": removed})
    try:
        deployment_id, domain = await service.deploy_preview_for_tenant(
            hook.tenant_id, git_url=hook.git_url, branch=branch,
            project=hook.project, port=hook.port,
        )
    except (ProviderAPIError, DockerEngineError, BuildError) as exc:
        raise _engine_exc_to_http(exc) from exc
    return JSONResponse(
        status_code=202,
        content={"ok": True, "preview": True, "deployment_id": deployment_id, "domain": domain},
    )


@router.get("/previews", response_model=list[PreviewSummary])
async def api_list_previews(
    request: Request,
    response: Response,
    project: str | None = None,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[PreviewSummary]:
    service = DeploysService(request)
    previews = await service.list_previews_for_tenant(
        session, current_admin.tenant_id, project=project
    )
    items = [
        PreviewSummary(
            id=p.id, project=p.project, branch=p.branch, preview_project=p.preview_project,
            domain=p.domain, last_deployment_id=p.last_deployment_id,
        )
        for p in previews
    ]
    return _paginate(response, items, limit, offset)


@router.delete("/previews/{preview_id}")
async def api_delete_preview(
    preview_id: str,
    request: Request,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    service = DeploysService(request)
    try:
        removed = await service.delete_preview_for_tenant(current_admin.tenant_id, preview_id)
    except DockerEngineError as exc:
        raise _engine_exc_to_http(exc) from exc
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Preview not found.")
    return {"ok": True}


@router.get("/admin/overview", response_model=PlatformOverview)
async def api_admin_overview(
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> PlatformOverview:
    """Aggregate platform state for the super-admin command center.

    Platform-admin only. Composes tenant status counts, headline totals, committed
    resource allocation, the pending-approval queue, and recent audit events into a
    single payload so the console renders the command center without fan-out.
    """
    # Tenant counts bucketed by lifecycle status (single grouped query).
    status_rows = (
        await session.execute(select(Tenant.status, func.count()).group_by(Tenant.status))
    ).all()
    status_map: dict[str, int] = {row[0]: row[1] for row in status_rows}
    tenant_status = TenantStatusCounts(
        active=status_map.get(TENANT_ACTIVE, 0),
        pending=status_map.get(TENANT_PENDING, 0),
        suspended=status_map.get(TENANT_SUSPENDED, 0),
        rejected=status_map.get(TENANT_REJECTED, 0),
        total=sum(status_map.values()),
    )

    # Resource counts bucketed by resource_type.
    resource_rows = (
        await session.execute(
            select(TenantResource.resource_type, func.count()).group_by(
                TenantResource.resource_type
            )
        )
    ).all()
    resource_map: dict[str, int] = {row[0]: row[1] for row in resource_rows}

    admins_total = await session.scalar(select(func.count()).select_from(AdminUser)) or 0
    plans_total = (
        await session.scalar(
            select(func.count()).select_from(Plan).where(Plan.is_archived.is_(False))
        )
        or 0
    )
    totals = PlatformTotals(
        tenants=tenant_status.total,
        admins=admins_total,
        apps=resource_map.get(RESOURCE_TYPE_APP, 0),
        databases=resource_map.get(RESOURCE_TYPE_DATABASE, 0),
        plans=plans_total,
    )

    # Committed resource allocation summed across every tenant resource.
    alloc = (
        await session.execute(
            select(
                func.coalesce(func.sum(TenantResource.cpu_millicores), 0),
                func.coalesce(func.sum(TenantResource.mem_mb), 0),
                func.coalesce(func.sum(TenantResource.disk_mb), 0),
            )
        )
    ).one()
    committed = PlatformResourceUsage(
        cpu_millicores=int(alloc[0] or 0),
        mem_mb=int(alloc[1] or 0),
        disk_mb=int(alloc[2] or 0),
    )

    # Pending-approval queue (oldest first), plan keys resolved in one extra query.
    pending = list(
        (
            await session.scalars(
                select(Tenant).where(Tenant.status == TENANT_PENDING).order_by(Tenant.created_at)
            )
        ).all()
    )
    plan_ids = {t.plan_id for t in pending if t.plan_id}
    plan_key_map: dict[str, str] = {}
    if plan_ids:
        plan_rows = list((await session.scalars(select(Plan).where(Plan.id.in_(plan_ids)))).all())
        plan_key_map = {p.id: p.key for p in plan_rows}
    pending_tenants = [
        _tenant_summary(t, plan_key_map.get(t.plan_id, "") if t.plan_id else "") for t in pending
    ]

    # Reseller revenue rolled up from the charge ledger + AI money across all tenants.
    from datetime import UTC, datetime, timedelta

    since = datetime.now(UTC) - timedelta(days=30)
    rev = (
        await session.execute(
            select(
                func.coalesce(func.sum(ResellerCharge.resale_price_cents), 0),
                func.coalesce(func.sum(ResellerCharge.margin_cents), 0),
                func.count(),
            )
        )
    ).one()
    resale_30d = await session.scalar(
        select(func.coalesce(func.sum(ResellerCharge.resale_price_cents), 0)).where(
            ResellerCharge.created_at >= since
        )
    ) or 0
    revenue = PlatformRevenue(
        resale_total_usd=int(rev[0] or 0) / 100,
        margin_total_usd=int(rev[1] or 0) / 100,
        resale_30d_usd=int(resale_30d) / 100,
        charges=int(rev[2] or 0),
    )

    credit_float = await session.scalar(
        select(func.coalesce(func.sum(TenantCredit.balance_micro_usd), 0))
    ) or 0
    ai_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(AiUsageEvent.billed_micro_usd), 0),
                func.count(),
            ).where(AiUsageEvent.created_at >= since)
        )
    ).one()
    ai_summary = PlatformAiSummary(
        credit_float_usd=int(credit_float) / MICRO_USD_PER_USD,
        spend_30d_usd=int(ai_row[0] or 0) / MICRO_USD_PER_USD,
        requests_30d=int(ai_row[1] or 0),
    )

    # Most recent audit events across the whole platform.
    events = list(
        (
            await session.scalars(
                select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(20)
            )
        ).all()
    )

    return PlatformOverview(
        tenant_status=tenant_status,
        totals=totals,
        committed_resources=committed,
        revenue=revenue,
        ai=ai_summary,
        pending_tenants=pending_tenants,
        recent_events=await _audit_event_summaries(session, list(events)),
    )


@router.get("/audit", response_model=AuditLogResponse)
async def api_audit_log(
    request: Request,
    limit: int = 50,
    offset: int = 0,
    action: str = "",
    actor: str = "",
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> AuditLogResponse:
    """Filtered, paginated platform audit log (platform-admin only).

    Audit events are platform-global (no tenant scope), so this is a super-admin
    surface. Filters: substring match on ``action`` and/or ``actor`` email.
    """
    limit = max(1, min(limit, 200))
    offset = max(0, offset)

    conditions = []
    if action.strip():
        conditions.append(AuditEvent.action.ilike(f"%{action.strip()}%"))
    if actor.strip():
        conditions.append(AuditEvent.actor_email.ilike(f"%{actor.strip()}%"))

    rows_q = select(AuditEvent)
    count_q = select(func.count()).select_from(AuditEvent)
    for condition in conditions:
        rows_q = rows_q.where(condition)
        count_q = count_q.where(condition)

    total = await session.scalar(count_q) or 0
    rows = list(
        (
            await session.scalars(
                rows_q.order_by(AuditEvent.created_at.desc()).limit(limit).offset(offset)
            )
        ).all()
    )
    return AuditLogResponse(
        events=await _audit_event_summaries(session, rows),
        total=int(total),
        limit=limit,
        offset=offset,
    )


@router.get("/audit/export.csv")
async def api_audit_log_csv(
    action: str = "",
    actor: str = "",
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> Response:
    """Download the (filtered) audit log as CSV — a compliance/record-keeping export.

    Same filters as ``/audit``; caps at 10k rows to bound the response."""
    import csv
    import io

    conditions = []
    if action.strip():
        conditions.append(AuditEvent.action.ilike(f"%{action.strip()}%"))
    if actor.strip():
        conditions.append(AuditEvent.actor_email.ilike(f"%{actor.strip()}%"))
    rows_q = select(AuditEvent)
    for condition in conditions:
        rows_q = rows_q.where(condition)
    rows = list(
        (await session.scalars(rows_q.order_by(AuditEvent.created_at.desc()).limit(10_000))).all()
    )

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    columns = ["created_at", "actor_email", "action", "target", "details", "team", "through"]
    writer.writerow(columns)
    for event in await _audit_event_summaries(session, rows):
        writer.writerow([plain_cell(getattr(event, column)) for column in columns])
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="audit-log.csv"'},
    )


# ── Reseller: Cloudflare plans + services on tenant zones (Path A) ─────────
def _cf_plan_summary(plan: dict) -> CloudflarePlanSummary:
    return CloudflarePlanSummary(
        id=str(plan.get("id") or ""),
        name=str(plan.get("name") or ""),
        price=float(plan.get("price") or 0),
        currency=str(plan.get("currency") or ""),
        frequency=str(plan.get("frequency") or ""),
        can_subscribe=bool(plan.get("can_subscribe")),
        is_subscribed=bool(plan.get("is_subscribed")),
    )


def _subscription_summary(sub: dict) -> ZoneSubscriptionSummary:
    rate_plan = sub.get("rate_plan") if isinstance(sub.get("rate_plan"), dict) else {}
    return ZoneSubscriptionSummary(
        id=str(sub.get("id") or ""),
        state=str(sub.get("state") or ""),
        price=float(sub.get("price") or 0),
        currency=str(sub.get("currency") or ""),
        frequency=str(sub.get("frequency") or ""),
        rate_plan_id=str((rate_plan or {}).get("id") or ""),
    )


@router.get(
    "/cloudflare/services", response_model=list[ResellableServiceSummary], dependencies=_ADDONS
)
async def api_cf_services(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _: AdminUser = Depends(get_current_api_admin),
) -> list[ResellableServiceSummary]:
    """The resellable Cloudflare catalog (plans + security/performance/developer services)."""
    items = [
        ResellableServiceSummary(
            key=s.key, name=s.name, category=s.category, activation=s.activation,
            rate_plan=s.rate_plan, description=s.description,
        )
        for s in ResellerService(request).catalog()
    ]
    return _paginate(response, items, limit, offset)


@router.get("/cloudflare/zones", response_model=AddonZonesResponse, dependencies=_ADDONS)
async def api_cf_zones(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AddonZonesResponse:
    """The team's zones with their plan and the services turned on."""
    service = ResellerService(request)
    if not service.client.is_configured():
        return AddonZonesResponse(configured=False, can_buy=False, zones=[])
    try:
        zones = await service.zones_for_tenant(session, current_admin.tenant_id)
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return AddonZonesResponse(
        configured=True, can_buy=service.can_buy(), zones=[AddonZoneSummary(**z) for z in zones]
    )


@router.get(
    "/cloudflare/zones/{zone_id}/plans", response_model=list[CloudflarePlanSummary], dependencies=_ADDONS
)
async def api_cf_zone_plans(
    zone_id: str,
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[CloudflarePlanSummary]:
    service = ResellerService(request)
    try:
        plans = await service.list_plans_for_tenant(session, current_admin.tenant_id, zone_id)
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return _paginate(response, [_cf_plan_summary(p) for p in plans], limit, offset)


@router.get(
    "/cloudflare/zones/{zone_id}/subscription", response_model=ZoneSubscriptionSummary, dependencies=_ADDONS
)
async def api_cf_zone_subscription(
    zone_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ZoneSubscriptionSummary:
    service = ResellerService(request)
    try:
        sub = await service.get_subscription_for_tenant(session, current_admin.tenant_id, zone_id)
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _subscription_summary(sub)


@router.post(
    "/cloudflare/zones/{zone_id}/subscription", response_model=ZoneSubscriptionSummary, dependencies=_ADDONS_WRITE
)
async def api_cf_activate_plan(
    zone_id: str,
    payload: PlanActivateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ZoneSubscriptionSummary:
    """Activate/upgrade a tenant zone's paid Cloudflare plan (gated by provider actions)."""
    service = ResellerService(request)
    try:
        result = await service.activate_plan_for_tenant(
            session, current_admin.tenant_id, zone_id,
            payload.rate_plan_id, frequency=payload.frequency,
        )
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return _subscription_summary(result)


@router.post(
    "/cloudflare/zones/{zone_id}/services/{service_key}/activate",
    response_model=ServiceActivateResponse,
    dependencies=_ADDONS_WRITE,
)
async def api_cf_activate_service(
    zone_id: str,
    service_key: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ServiceActivateResponse:
    """Activate a resellable Cloudflare service on a tenant zone (gated by provider actions)."""
    service = ResellerService(request)
    try:
        out = await service.activate_service_for_tenant(
            session, current_admin.tenant_id, zone_id, service_key
        )
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return ServiceActivateResponse(
        service=str(out.get("service") or service_key),
        note=str(out.get("note") or ""),
        state=str((out.get("result") or {}).get("state") or ""),
    )


# ── Reseller: AI models (OpenRouter per-tenant runtime keys) ────────────────
def _ai_model_summary(model: dict) -> AiModelSummary:
    pricing = model.get("pricing") if isinstance(model.get("pricing"), dict) else {}
    return AiModelSummary(
        id=str(model.get("id") or ""),
        name=str(model.get("name") or ""),
        context_length=int(model.get("context_length") or 0),
        prompt_price=str((pricing or {}).get("prompt") or ""),
        completion_price=str((pricing or {}).get("completion") or ""),
    )


def _ai_key_summary(data: dict, projects: dict[str, str] | None = None) -> AiKeySummary:
    return AiKeySummary(
        project=(projects or {}).get(data.get("project_id") or "", ""),
        hash=str(data.get("hash") or ""),
        label=str(data.get("label") or ""),
        name=str(data.get("name") or ""),
        limit=data.get("limit"),
        usage=float(data.get("usage") or 0),
        usage_monthly=(
            float(data["usage_monthly"]) if data.get("usage_monthly") is not None else None
        ),
        unknown=bool(data.get("unknown")),
        disabled=bool(data.get("disabled")),
    )


@router.get("/ai/models", response_model=list[AiModelSummary], dependencies=_AI)
async def api_ai_models(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _: AdminUser = Depends(get_current_api_admin),
) -> list[AiModelSummary]:
    """The resellable OpenRouter model catalog."""
    try:
        models = await AiResellerService(request).list_models()
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return _paginate(response, [_ai_model_summary(m) for m in models], limit, offset)


@router.get("/ai/keys", response_model=list[AiKeySummary], dependencies=_AI)
async def api_ai_keys(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[AiKeySummary]:
    keys = await AiResellerService(request).list_keys_for_tenant(session, current_admin.tenant_id)
    projects = await project_slugs(session, current_admin.tenant_id or "")
    return _paginate(response, [_ai_key_summary(k, projects) for k in keys], limit, offset)


@router.post("/ai/keys", response_model=AiKeyCreated, dependencies=_AI_WRITE)
async def api_ai_provision_key(
    payload: AiKeyProvisionRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AiKeyCreated:
    """Provision a per-tenant OpenRouter runtime key (secret returned once)."""
    service = AiResellerService(request)
    project_id = await _project_of(session, current_admin, payload.project)
    try:
        out = await service.provision_key_for_tenant(
            session, current_admin.tenant_id,
            label=payload.label, limit=payload.limit, limit_reset=payload.limit_reset,
            project_id=project_id,
        )
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return AiKeyCreated(
        key=str(out.get("key") or ""), hash=str(out.get("hash") or ""),
        label=str(out.get("label") or ""), limit=out.get("limit"),
    )


@router.patch("/ai/keys/{key_hash}", response_model=AiKeySummary, dependencies=_AI_WRITE)
async def api_ai_update_key(
    key_hash: str,
    payload: AiKeyUpdateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AiKeySummary:
    service = AiResellerService(request)
    try:
        data = await service.update_key_for_tenant(
            session, current_admin.tenant_id, key_hash,
            limit=payload.limit, disabled=payload.disabled,
        )
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return _ai_key_summary(data)


@router.delete("/ai/keys/{key_hash}", dependencies=_AI_WRITE)
async def api_ai_revoke_key(
    key_hash: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    service = AiResellerService(request)
    try:
        await service.revoke_key_for_tenant(session, current_admin.tenant_id, key_hash)
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return {"ok": True}


# ── AI gateway: metered shared-key chat (Model A) + prepaid credit wallet ──
@router.get("/ai/status", response_model=AiStatusResponse, dependencies=_AI)
async def api_ai_status(
    request: Request,
    _: AdminUser = Depends(get_current_api_admin),
) -> AiStatusResponse:
    """Which AI billing mode is live + the shared gateway key's remaining balance."""
    service = AiResellerService(request)
    credits = await service.platform_credits()
    total = float(credits.get("total_credits", 0) or 0)
    used = float(credits.get("total_usage", 0) or 0)
    return AiStatusResponse(
        mode=service.mode(),
        configured=service.mode() != "disabled",
        platform_credit_usd=max(0.0, total - used),
        platform_used_usd=used,
    )


@router.post("/ai/chat", response_model=AiChatResponse)
async def api_ai_chat(
    payload: AiChatRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AiChatResponse:
    """Gateway chat completion, metered into the tenant's prepaid credit wallet."""
    service = AiResellerService(request)
    body = payload.model_dump(exclude_none=True)
    try:
        out = await service.chat_for_tenant(session, current_admin.tenant_id, body=body)
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return AiChatResponse(
        completion=out.get("completion", {}),
        usage=AiChatUsage(**out.get("usage", {})),
        balance_usd=float(out.get("balance_usd", 0.0)),
    )


@router.get("/ai/usage", response_model=AiUsageReport, dependencies=_AI)
async def api_ai_usage(
    request: Request,
    days: int = 30,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AiUsageReport:
    """Per-tenant AI spend: totals, per-model breakdown, and recent metered calls."""
    data = await AiResellerService(request).usage_for_tenant(
        session, current_admin.tenant_id, days=max(1, min(days, 365))
    )
    return AiUsageReport(
        total_billed_usd=data["total_billed_usd"],
        total_cost_usd=data["total_cost_usd"],
        total_requests=data["total_requests"],
        by_model=data["by_model"],
        events=[AiUsageEventSummary(**e) for e in data["events"]],
    )


def _credit_balance_response(balance_micro: int, txns) -> CreditBalanceResponse:
    return CreditBalanceResponse(
        balance_usd=balance_micro / MICRO_USD_PER_USD,
        transactions=[
            CreditTransactionSummary(
                kind=t.kind, amount_usd=t.delta_micro_usd / MICRO_USD_PER_USD,
                reference=t.reference, created_at=_when(t.created_at),
            )
            for t in txns
        ],
    )


@router.get("/billing/credits", response_model=CreditBalanceResponse, dependencies=_USAGE)
async def api_billing_credits(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> CreditBalanceResponse:
    """The caller tenant's prepaid AI credit balance + recent wallet transactions."""
    svc = CreditService(session)
    tenant_id = current_admin.tenant_id or ""
    return _credit_balance_response(await svc.balance(tenant_id), await svc.transactions(tenant_id))


@router.get(
    "/billing/credits/overview", response_model=list[TenantCreditOverview], dependencies=_USAGE_PLATFORM
)
async def api_billing_credits_overview(
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> list[TenantCreditOverview]:
    """Platform-admin: every tenant's AI credit balance + 30-day spend."""
    rows = await CreditService(session).overview()
    return _paginate(response, [TenantCreditOverview(**r) for r in rows], limit, offset)


@router.post("/billing/credits", response_model=CreditBalanceResponse, dependencies=_USAGE_PLATFORM)
async def api_billing_topup(
    payload: CreditTopupRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> CreditBalanceResponse:
    """Platform-admin: add prepaid AI credit to a tenant's wallet (after payment)."""
    tenant = await session.get(Tenant, payload.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found.")
    svc = CreditService(session)
    await svc.topup(
        payload.tenant_id, round(payload.amount_usd * MICRO_USD_PER_USD), reference="admin top-up"
    )
    record(session, current_admin, "credit.add", tenant.slug, f"${payload.amount_usd:,.2f}")
    return _credit_balance_response(
        await svc.balance(payload.tenant_id), await svc.transactions(payload.tenant_id)
    )


# ── Reseller billing: pricing rules + charge ledger (slice 1) ──────────────
def _pricing_rule_summary(rule) -> PricingRuleSummary:
    return PricingRuleSummary(
        offering_key=rule.offering_key, provider=rule.provider, cost_shape=rule.cost_shape,
        wholesale_cost_cents=rule.wholesale_cost_cents, unit=rule.unit,
        rule=rule.rule, rule_value=rule.rule_value,
        resale_price_cents=compute_resale_cents(rule.wholesale_cost_cents, rule.rule, rule.rule_value),
    )


def _charge_summary(charge) -> ResellerChargeSummary:
    return ResellerChargeSummary(
        id=charge.id, tenant_id=charge.tenant_id, offering_key=charge.offering_key,
        provider=charge.provider, wholesale_cost_cents=charge.wholesale_cost_cents,
        resale_price_cents=charge.resale_price_cents, margin_cents=charge.margin_cents,
        status=charge.status, created_at=_when(charge.created_at),
    )


@router.get(
    "/billing/pricing", response_model=list[PricingRuleSummary], dependencies=_USAGE_PLATFORM
)
async def api_billing_pricing(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> list[PricingRuleSummary]:
    service = BillingService(session, request.state.settings)
    rules = await service.list_rules()
    return _paginate(response, [_pricing_rule_summary(r) for r in rules], limit, offset)


@router.put(
    "/billing/pricing/{offering_key}", response_model=PricingRuleSummary, dependencies=_USAGE_PLATFORM
)
async def api_billing_set_pricing(
    offering_key: str,
    payload: PricingRuleRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> PricingRuleSummary:
    """Set/replace the pricing rule for an offering (platform-admin)."""
    service = BillingService(session, request.state.settings)
    rule = await service.set_rule(
        offering_key, provider=payload.provider, cost_shape=payload.cost_shape,
        wholesale_cost_cents=payload.wholesale_cost_cents, unit=payload.unit,
        rule=payload.rule, rule_value=payload.rule_value,
    )
    return _pricing_rule_summary(rule)


@router.get("/billing/quote/{offering_key}", response_model=PriceQuote, dependencies=_USAGE)
async def api_billing_quote(
    offering_key: str,
    request: Request,
    wholesale_cents: int | None = None,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(get_current_api_admin),
) -> PriceQuote:
    """Resolve the resale price for an offering (its rule, else the platform default markup)."""
    service = BillingService(session, request.state.settings)
    try:
        quote = await service.quote(offering_key, wholesale_cents=wholesale_cents)
    except BillingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return PriceQuote(**quote)


@router.get("/billing/charges", response_model=list[ResellerChargeSummary], dependencies=_USAGE)
async def api_billing_charges(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[ResellerChargeSummary]:
    """The reseller charge ledger — platform-admins see all tenants; others see their own."""
    service = BillingService(session, request.state.settings)
    tenant_scope = None if current_admin.role == ROLE_PLATFORM_ADMIN else current_admin.tenant_id
    charges = await service.list_charges(tenant_id=tenant_scope)
    return _paginate(response, [_charge_summary(c) for c in charges], limit, offset)


@router.get("/admin", response_model=AdminResponse)
async def api_admin(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> AdminResponse:
    admins = list(
        (
            await session.scalars(
                select(AdminUser)
                .where(AdminUser.tenant_id == current_admin.tenant_id)
                .order_by(AdminUser.created_at)
            )
        ).all()
    )
    providers = [
        _provider_summary(
            "Mailcow",
            bool(request.state.settings.mailcow_url and request.state.settings.mailcow_api_key),
            request.state.settings.mailcow_url or "Missing URL and API key",
        ),
        _provider_summary(
            "Cloudflare",
            bool(request.state.settings.cloudflare_api_token),
            "Scoped token present" if request.state.settings.cloudflare_api_token else "Missing API token",
        ),
    ]
    return AdminResponse(admins=[_admin_summary(admin) for admin in admins], providers=providers)


@router.post("/tenants", response_model=TenantSummary)
async def api_create_tenant(
    payload: TenantCreateRequest,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    normalized_slug = auth_service.normalize_slug(payload.slug)
    existing = await auth_service.get_tenant_by_slug(normalized_slug)
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Tenant slug already exists.")

    tenant = Tenant(name=payload.name.strip(), slug=normalized_slug, status=TENANT_ACTIVE)
    session.add(tenant)
    await session.flush()
    return _tenant_summary(tenant)


@router.get("/tenants", response_model=list[TenantSummary])
async def api_list_tenants(
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> list[TenantSummary]:
    tenants = list((await session.scalars(select(Tenant).order_by(Tenant.created_at, Tenant.id))).all())
    # Build a plan_id → plan_key map for all tenants in one query
    plan_ids = {t.plan_id for t in tenants if t.plan_id}
    plan_key_map: dict[str, str] = {}
    if plan_ids:
        plans = list((await session.scalars(select(Plan).where(Plan.id.in_(plan_ids)))).all())
        plan_key_map = {p.id: p.key for p in plans}
    items = [
        _tenant_summary(t, plan_key_map.get(t.plan_id, "") if t.plan_id else "") for t in tenants
    ]
    return _paginate(response, items, limit, offset)


@router.post("/tenants/{tenant_slug}/activate", response_model=TenantSummary)
async def api_activate_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    tenant.status = TENANT_ACTIVE
    await session.flush()
    return _tenant_summary(tenant)


@router.post("/tenants/{tenant_slug}/deactivate", response_model=TenantSummary)
async def api_deactivate_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    tenant.status = TENANT_SUSPENDED
    await session.flush()
    return _tenant_summary(tenant)


async def _resolve_plan_key(session: AsyncSession, plan_id: str | None) -> str:
    if not plan_id:
        return ""
    plan = await session.get(Plan, plan_id)
    return plan.key if plan else ""


@router.post("/tenants/{tenant_slug}/approve", response_model=TenantSummary)
async def api_approve_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    if tenant.status != TENANT_PENDING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot approve a tenant in status '{tenant.status}'.",
        )
    tenant.status = TENANT_ACTIVE
    session.add(AuditEvent(
        actor_email=current_admin.email,
        action="tenant.approve",
        target=tenant_slug,
        details="",
    ))
    await session.flush()
    await account_was_approved(session, tenant)
    plan_key = await _resolve_plan_key(session, tenant.plan_id)
    return _tenant_summary(tenant, plan_key)


@router.post("/tenants/{tenant_slug}/reject", response_model=TenantSummary)
async def api_reject_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    if tenant.status != TENANT_PENDING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot reject a tenant in status '{tenant.status}'.",
        )
    tenant.status = TENANT_REJECTED
    session.add(AuditEvent(
        actor_email=current_admin.email,
        action="tenant.reject",
        target=tenant_slug,
        details="",
    ))
    await session.flush()
    await account_was_refused(session, tenant)
    plan_key = await _resolve_plan_key(session, tenant.plan_id)
    return _tenant_summary(tenant, plan_key)


@router.post("/tenants/{tenant_slug}/suspend", response_model=TenantSummary)
async def api_suspend_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    if tenant.status != TENANT_ACTIVE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot suspend a tenant in status '{tenant.status}'.",
        )
    tenant.status = TENANT_SUSPENDED
    session.add(AuditEvent(
        actor_email=current_admin.email,
        action="tenant.suspend",
        target=tenant_slug,
        details="",
    ))
    await session.flush()
    plan_key = await _resolve_plan_key(session, tenant.plan_id)
    return _tenant_summary(tenant, plan_key)


@router.post("/tenants/{tenant_slug}/reactivate", response_model=TenantSummary)
async def api_reactivate_tenant(
    tenant_slug: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    if tenant.status != TENANT_SUSPENDED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot reactivate a tenant in status '{tenant.status}'.",
        )
    tenant.status = TENANT_ACTIVE
    session.add(AuditEvent(
        actor_email=current_admin.email,
        action="tenant.reactivate",
        target=tenant_slug,
        details="",
    ))
    await session.flush()
    plan_key = await _resolve_plan_key(session, tenant.plan_id)
    return _tenant_summary(tenant, plan_key)


@router.put(
    "/tenants/{tenant_slug}/plan", response_model=TenantSummary, dependencies=_USAGE_PLATFORM
)
async def api_change_tenant_plan(
    tenant_slug: str,
    payload: TenantPlanRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> TenantSummary:
    """Put a team on another plan. 409 when it has more than the plan allows: send
    ``even_if_over`` to change it anyway."""
    tenant = await AuthService(session).get_tenant_by_slug(tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found.")
    try:
        plan = await TeamPlanService(session, MailService(request)).change(
            current_admin, tenant, payload.plan_key, even_if_over=payload.even_if_over
        )
    except PlanRefused as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except PlanTooSmall as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _tenant_summary(tenant, plan.key)


@router.post("/tenant-admins", response_model=AdminSummary)
async def api_create_tenant_admin(
    payload: TenantAdminCreateRequest,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> AdminSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(payload.tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")

    normalized_email = auth_service.normalize_email(payload.email)
    existing = await auth_service.get_admin_by_email(normalized_email)
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Admin email already exists.")

    admin = AdminUser(
        tenant_id=tenant.id,
        email=normalized_email,
        full_name=payload.full_name.strip(),
        password_hash=auth_service.hash_password(payload.password),
        is_active=True,
    )
    session.add(admin)
    await session.flush()
    refreshed = await auth_service.get_admin_by_id(admin.id)
    assert refreshed is not None
    return _admin_summary(refreshed)


@router.post("/tenant-resources", response_model=TenantResourceSummary)
async def api_create_tenant_resource(
    payload: TenantResourceCreateRequest,
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(require_platform_admin),
) -> TenantResourceSummary:
    auth_service = AuthService(session)
    tenant = await auth_service.get_tenant_by_slug(payload.tenant_slug)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    if payload.provider.strip().lower() == "coolify":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Coolify apps are no longer managed by the panel; import them with `tetra import`.",
        )

    resource = await session.scalar(
        select(TenantResource).where(
            TenantResource.provider == payload.provider.strip().lower(),
            TenantResource.resource_type == payload.resource_type.strip().lower(),
            TenantResource.external_id == payload.external_id.strip(),
        )
    )
    if resource is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Resource already assigned.")

    resource = TenantResource(
        tenant_id=tenant.id,
        provider=payload.provider.strip().lower(),
        resource_type=payload.resource_type.strip().lower(),
        external_id=payload.external_id.strip(),
        display_name=payload.display_name.strip() or payload.external_id.strip(),
    )
    session.add(resource)
    await session.flush()
    await session.refresh(resource, attribute_names=["tenant"])
    return _tenant_resource_summary(resource)


# ---------------------------------------------------------------------------
# Plans endpoints  (/api/v1/plans)
# ---------------------------------------------------------------------------

def _plan_summary(plan) -> PlanSummary:
    return PlanSummary(
        id=plan.id,
        key=plan.key,
        name=plan.name,
        description=plan.description,
        price_cents=plan.price_cents,
        currency=plan.currency,
        max_apps=plan.max_apps,
        max_domains=plan.max_domains,
        max_mailboxes=plan.max_mailboxes,
        mail_storage_mb=plan.mail_storage_mb,
        cpu_millicores=plan.cpu_millicores,
        mem_mb=plan.mem_mb,
        disk_mb=plan.disk_mb,
        is_archived=plan.is_archived,
        is_default=plan.key == DEFAULT_PLAN_KEY,
        sort_order=plan.sort_order,
    )


@router.get("/plans", response_model=list[PlanSummary], dependencies=_USAGE_PLATFORM)
async def api_list_plans(
    response: Response,
    include_archived: bool = False,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    _: AdminUser = Depends(get_current_api_admin),
) -> list[PlanSummary]:
    service = PlanService(session)
    plans = await service.list_plans(include_archived=include_archived)
    return _paginate(response, [_plan_summary(p) for p in plans], limit, offset)


@router.post("/plans", response_model=PlanSummary, dependencies=_USAGE_PLATFORM)
async def api_create_plan(
    payload: PlanCreateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> PlanSummary:
    service = PlanService(session)
    try:
        plan = await service.create(
            key=payload.key,
            name=payload.name,
            description=payload.description,
            price_cents=payload.price_cents,
            currency=payload.currency,
            max_apps=payload.max_apps,
            max_domains=payload.max_domains,
            cpu_millicores=payload.cpu_millicores,
            mem_mb=payload.mem_mb,
            disk_mb=payload.disk_mb,
            sort_order=payload.sort_order,
            max_mailboxes=payload.max_mailboxes,
            mail_storage_mb=payload.mail_storage_mb,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    record(session, current_admin, "plan.create", plan.key)
    return _plan_summary(plan)


@router.patch("/plans/{plan_id}", response_model=PlanSummary, dependencies=_USAGE_PLATFORM)
async def api_update_plan(
    plan_id: str,
    payload: PlanUpdateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> PlanSummary:
    service = PlanService(session)
    update_fields = payload.model_dump(exclude_none=True)
    plan = await service.get_by_id(plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found.")
    changes = describe_changes(plan, update_fields)
    try:
        await service.update(plan_id, **update_fields)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if changes:
        record(session, current_admin, "plan.update", plan.key, changes)
    return _plan_summary(plan)


@router.post("/plans/{plan_id}/archive", response_model=PlanSummary, dependencies=_USAGE_PLATFORM)
async def api_archive_plan(
    plan_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_platform_admin),
) -> PlanSummary:
    service = PlanService(session)
    try:
        plan = await service.archive(plan_id)
    except PlanInUse as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found.")
    record(session, current_admin, "plan.archive", plan.key)
    return _plan_summary(plan)


# ---------------------------------------------------------------------------
# Usage endpoint  (/api/v1/usage)
# ---------------------------------------------------------------------------

async def _resolve_plan_for_tenant(session: AsyncSession, tenant_id: str) -> Plan | None:
    """Return the Plan for the tenant, falling back to the free plan, then None."""
    tenant = await session.get(Tenant, tenant_id)
    plan: Plan | None = None
    if tenant and tenant.plan_id:
        plan = await session.get(Plan, tenant.plan_id)
    if plan is None:
        plan = await session.scalar(select(Plan).where(Plan.key == "free"))
    return plan


@router.get("/usage", response_model=UsageResponse, dependencies=_USAGE)
async def api_usage(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> UsageResponse:
    """Return the calling tenant's quota usage versus their plan limits.

    Accessible by any authenticated admin for their own tenant — not gated to
    platform-admin.  Only ``apps`` is enforced; cpu/mem/disk/domains are advisory.
    """
    tenant_id = current_admin.tenant_id

    # --- usage from QuotaService ---
    quota_svc = QuotaService(session, tenant_id)
    used = await quota_svc.usage()

    # --- plan limits ---
    plan = await _resolve_plan_for_tenant(session, tenant_id)
    if plan is not None:
        plan_key = plan.key
        apps_limit = plan.max_apps
        cpu_limit = plan.cpu_millicores
        mem_limit = plan.mem_mb
        disk_limit = plan.disk_mb
        domains_limit = plan.max_domains
    else:
        # Absolute fallback — no plan row at all.
        from app.services.quota import DEFAULT_FREE_MAX_APPS
        plan_key = ""
        apps_limit = DEFAULT_FREE_MAX_APPS
        cpu_limit = 0
        mem_limit = 0
        disk_limit = 0
        domains_limit = 0

    # --- domains used: count DNS-zone TenantResource rows ---
    domains_used: int = (
        await session.scalar(
            select(func.count()).select_from(TenantResource).where(
                TenantResource.tenant_id == tenant_id,
                TenantResource.resource_type == RESOURCE_TYPE_DNS_ZONE,
            )
        )
    ) or 0

    # --- mail: counted in Mailcow, when Mailcow answers ---
    mailboxes_used = mail_storage_used = None
    try:
        mail = await MailService(request).usage_for_tenant(session, tenant_id)
        mailboxes_used, mail_storage_used = mail.mailboxes_used, mail.storage_mb_used
    except ProviderAPIError:
        pass  # Unknown, which isn't 0.

    return UsageResponse(
        plan_key=plan_key,
        plan_name=plan.name if plan is not None else "",
        mailboxes_used=mailboxes_used,
        mailboxes_limit=plan.max_mailboxes if plan is not None else 0,
        mail_storage_mb_used=mail_storage_used,
        mail_storage_mb_limit=plan.mail_storage_mb if plan is not None else 0,
        apps_used=used["apps"],
        apps_limit=apps_limit,
        cpu_millicores_used=used["cpu_millicores"],
        cpu_millicores_limit=cpu_limit,
        mem_mb_used=used["mem_mb"],
        mem_mb_limit=mem_limit,
        disk_mb_used=used["disk_mb"],
        disk_mb_limit=disk_limit,
        domains_used=domains_used,
        domains_limit=domains_limit,
        enforced=["apps"],
    )


# ── Object storage: resell Cloudflare R2 buckets ───────────────────────────
@router.get("/storage/status", response_model=StorageStatusResponse, dependencies=_STORAGE)
async def api_storage_status(
    request: Request,
    _: AdminUser = Depends(get_current_api_admin),
) -> StorageStatusResponse:
    service = StorageService(request)
    return StorageStatusResponse(
        configured=service.is_configured(),
        can_issue_credentials=service.client.can_issue_credentials(),
        endpoint=service.client.s3_endpoint if service.is_configured() else "",
    )


@router.get("/storage/buckets", response_model=list[BucketSummary], dependencies=_STORAGE)
async def api_list_buckets(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[BucketSummary]:
    rows = await StorageService(request).list_buckets_for_tenant(session, current_admin.tenant_id)
    projects = await project_slugs(session, current_admin.tenant_id or "")
    summaries = [
        BucketSummary(
            name=r["name"], display_name=r["display_name"], endpoint=r["endpoint"],
            project=projects.get(r["project_id"] or "", ""),
        )
        for r in rows
    ]
    return _paginate(response, summaries, limit, offset)


@router.post("/storage/buckets", response_model=BucketCreated, dependencies=_STORAGE_WRITE)
async def api_provision_bucket(
    payload: BucketProvisionRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> BucketCreated:
    """Provision a tenant R2 bucket; S3 credentials (if configured) are returned ONCE."""
    service = StorageService(request)
    project_id = await _project_of(session, current_admin, payload.project)
    try:
        out = await service.provision_bucket_for_tenant(
            session, current_admin.tenant_id, name=payload.name, project_id=project_id
        )
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return BucketCreated(**out)


@router.delete("/storage/buckets/{name}", dependencies=_STORAGE_WRITE)
async def api_delete_bucket(
    name: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    service = StorageService(request)
    try:
        await service.delete_bucket_for_tenant(session, current_admin.tenant_id, name)
    except ResellerError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except ProviderAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
    return {"ok": True}


# ── Scheduled jobs (cron-triggered HTTP, run by the in-process scheduler) ───
async def _project_of(session: AsyncSession, admin: AdminUser, slug: str) -> str | None:
    """The id of the team's project with that address, None for no project."""
    if not slug.strip():
        return None
    try:
        return await project_id_of(session, admin.tenant_id or "", slug.strip())
    except ProjectNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.") from exc


def _job_summary(job, projects: dict[str, str] | None = None) -> ScheduledJobSummary:
    return ScheduledJobSummary(
        project=(projects or {}).get(job.project_id or "", ""),
        id=job.id, name=job.name, cron=job.cron, url=job.url, method=job.method,
        enabled=job.enabled,
        last_run_at=_when(job.last_run_at),
        last_status=job.last_status, last_detail=job.last_detail,
    )


@router.get("/jobs", response_model=list[ScheduledJobSummary], dependencies=_CRON)
async def api_list_jobs(
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[ScheduledJobSummary]:
    jobs = await JobsService(session).list_for_tenant(current_admin.tenant_id)
    projects = await project_slugs(session, current_admin.tenant_id or "")
    return _paginate(response, [_job_summary(j, projects) for j in jobs], limit, offset)


@router.post("/jobs", response_model=ScheduledJobSummary, dependencies=_CRON)
async def api_create_job(
    payload: JobCreateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ScheduledJobSummary:
    project_id = await _project_of(session, current_admin, payload.project)
    try:
        job = await JobsService(session).create(
            current_admin.tenant_id,
            name=payload.name, cron=payload.cron, url=payload.url, method=payload.method,
            project_id=project_id,
        )
    except JobError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _job_summary(job, {project_id: payload.project} if project_id else {})


@router.patch("/jobs/{job_id}", response_model=ScheduledJobSummary, dependencies=_CRON)
async def api_update_job(
    job_id: str,
    payload: JobUpdateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ScheduledJobSummary:
    try:
        job = await JobsService(session).update(
            current_admin.tenant_id, job_id,
            cron=payload.cron, url=payload.url, method=payload.method, enabled=payload.enabled,
        )
    except JobError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _job_summary(job, await project_slugs(session, current_admin.tenant_id or ""))


@router.delete("/jobs/{job_id}", dependencies=_CRON)
async def api_delete_job(
    job_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    try:
        await JobsService(session).delete(current_admin.tenant_id, job_id)
    except JobError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return {"ok": True}


@router.get("/jobs/{job_id}/runs", response_model=list[JobRunSummary], dependencies=_CRON)
async def api_job_runs(
    job_id: str,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[JobRunSummary]:
    try:
        runs = await JobsService(session).list_runs(current_admin.tenant_id, job_id)
    except JobError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    items = [
        JobRunSummary(
            status=r.status, detail=r.detail, duration_ms=r.duration_ms,
            started_at=_when(r.started_at),
        )
        for r in runs
    ]
    return _paginate(response, items, limit, offset)


# ── Team / RBAC ──────────────────────────────────────────────────────────────
def _team_member_summary(m: AdminUser, ai_apps: int = 0) -> TeamMemberSummary:
    return TeamMemberSummary(
        id=m.id,
        email=m.email,
        full_name=m.full_name,
        role=m.role,
        is_active=m.is_active,
        last_login_at=_when(m.last_login_at),
        created_at=_when(m.created_at),
        photo=m.photo or "",
        ai_apps=ai_apps,
    )


def _team_invite_summary(i) -> TeamInviteSummary:
    return TeamInviteSummary(
        id=i.id,
        email=i.email,
        role=i.role,
        status=i.status,
        created_at=_when(i.created_at),
        expires_at=_when(i.expires_at),
    )


@router.get("/team", response_model=TeamResponse)
async def api_team(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> TeamResponse:
    service = TeamService(session)
    members = await service.list_members(current_admin.tenant_id)
    invites = await service.list_invites(current_admin.tenant_id)
    ai_apps: dict[str, int] = {}
    if current_admin.role in {ROLE_OWNER, ROLE_PLATFORM_ADMIN}:
        ai_apps = await ApiTokenService(session, KIND_MCP).count_by_person(current_admin.tenant_id)
    return TeamResponse(
        members=[_team_member_summary(m, ai_apps.get(m.id, 0)) for m in members],
        invites=[_team_invite_summary(i) for i in invites],
    )


@router.post("/team/invites", response_model=InviteCreateResponse)
async def api_create_invite(
    payload: InviteCreateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> InviteCreateResponse:
    try:
        team = TeamService(session)
        invite, raw_token = await team.create_invite(
            current_admin.tenant_id, current_admin, payload.email, payload.role
        )
    except TeamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    record(session, current_admin, "team.invite", invite.email, invite.role)
    # Saved now: the session commits only after the answer has gone out, and the link may be used
    # at once.
    await session.commit()
    # Relative path — the console prepends its own origin to build the share URL.
    return InviteCreateResponse(
        invite=_team_invite_summary(invite),
        token=raw_token,
        accept_url=f"/auth/accept-invite?token={raw_token}",
        emailed=team.emailed,
    )


@router.delete("/team/invites/{invite_id}")
async def api_revoke_invite(
    invite_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> dict[str, bool]:
    try:
        invite = await TeamService(session).revoke_invite(current_admin.tenant_id, invite_id)
    except TeamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    record(session, current_admin, "team.invite_cancel", invite.email)
    return {"ok": True}


@router.post("/team/members/{member_id}/role", response_model=TeamMemberSummary)
async def api_change_member_role(
    member_id: str,
    payload: RoleChangeRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> TeamMemberSummary:
    try:
        member = await TeamService(session).change_role(
            current_admin.tenant_id, member_id, payload.role
        )
    except TeamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    record(session, current_admin, "team.role", member.email, member.role)
    return _team_member_summary(member)


@router.delete("/team/members/{member_id}", response_model=TeamMemberSummary)
async def api_remove_member(
    member_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> TeamMemberSummary:
    try:
        member = await TeamService(session).remove_member(
            current_admin.tenant_id, member_id, current_admin
        )
    except TeamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    record(session, current_admin, "team.remove", member.email)
    return _team_member_summary(member)


@router.delete("/team/members/{member_id}/ai-apps")
async def api_disconnect_member_ai_apps(
    member_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> dict[str, int]:
    """Disconnect every AI app of one person. They stay in the team and can connect again."""
    try:
        member = await TeamService(session).member(current_admin.tenant_id, member_id)
    except TeamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    disconnected = await ApiTokenService(session, KIND_MCP).revoke_all(member)
    if disconnected:
        record(session, current_admin, "team.ai_apps", member.email, str(disconnected))
    return {"disconnected": disconnected}


@router.get("/auth/invite", response_model=InvitePreviewResponse)
async def api_preview_invite(
    token: str,
    session: AsyncSession = DB_SESSION,
) -> InvitePreviewResponse:
    """Public — resolve a redeemable invite so the accept page can show who/what
    it's for. 404 for unknown/expired/used tokens (no information leak)."""
    invite = await TeamService(session).peek_invite(token)
    if invite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invite is invalid or expired.")
    tenant = await session.get(Tenant, invite.tenant_id)
    return InvitePreviewResponse(
        tenant_name=tenant.name if tenant else "",
        email=invite.email,
        role=invite.role,
    )


@router.post("/auth/accept-invite", response_model=AuthResponse)
async def api_accept_invite(
    request: Request,
    payload: AcceptInviteRequest,
    session: AsyncSession = DB_SESSION,
) -> AuthResponse:
    """Public — redeem an invite to create the teammate's login, then sign them in. Somebody
    who comes back and has a second step gets no token: they sign in with it."""
    try:
        async with SignInLimits.of(request).attempt():
            admin = await TeamService(session).accept_invite(
                payload.token, payload.full_name, payload.password
            )
    except TeamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    token = "" if admin.totp_enabled else create_api_token(request.state.settings, admin)
    return AuthResponse(token=token, admin=_admin_summary(admin))


# ── Single sign-on (OIDC) ────────────────────────────────────────────────────
def _sso_config_response(config) -> SSOConfigResponse:
    if config is None:
        return SSOConfigResponse(configured=False, enabled=False)
    return SSOConfigResponse(
        configured=True,
        enabled=config.enabled,
        provider_label=config.provider_label,
        issuer=config.issuer,
        client_id=config.client_id,
        has_secret=bool(config.client_secret_enc),
        allowed_domains=config.allowed_domains,
        default_role=config.default_role,
    )


@router.get("/sso", response_model=SSOConfigResponse)
async def api_get_sso(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> SSOConfigResponse:
    config = await SSOService(session).get_config(current_admin.tenant_id)
    return _sso_config_response(config)


@router.put("/sso", response_model=SSOConfigResponse)
async def api_put_sso(
    payload: SSOConfigRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> SSOConfigResponse:
    try:
        config = await SSOService(session).upsert_config(
            current_admin.tenant_id,
            issuer=payload.issuer,
            client_id=payload.client_id,
            client_secret=payload.client_secret or None,
            allowed_domains=payload.allowed_domains,
            default_role=payload.default_role,
            provider_label=payload.provider_label,
            enabled=payload.enabled,
        )
    except SSOError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _sso_config_response(config)


@router.delete("/sso")
async def api_delete_sso(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> dict[str, bool]:
    await SSOService(session).delete_config(current_admin.tenant_id)
    return {"ok": True}


@router.get("/auth/sso/{slug}/authorize", response_model=SSOAuthorizeResponse)
async def api_sso_authorize(
    slug: str,
    redirect_uri: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
) -> SSOAuthorizeResponse:
    """Public — build the IdP authorize URL for a workspace's SSO login."""
    try:
        url = await SSOService(session).build_authorize_url(
            request.state.settings, slug, redirect_uri
        )
    except SSOError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return SSOAuthorizeResponse(authorize_url=url)


@router.post("/auth/sso/callback", response_model=AuthResponse)
async def api_sso_callback(
    request: Request,
    payload: SSOCallbackRequest,
    session: AsyncSession = DB_SESSION,
) -> AuthResponse:
    """Public — exchange the IdP code, provision the member, sign them in."""
    try:
        admin = await SSOService(session).handle_callback(
            request.state.settings, payload.code, payload.state, payload.redirect_uri
        )
    except SSOError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    token = create_api_token(request.state.settings, admin)
    return AuthResponse(token=token, admin=_admin_summary(admin))
