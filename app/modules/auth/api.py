"""`/api/v1/auth`: signing in, signing up, and a new password."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.api.answers import AdminSummary, AuthResponse, admin_summary
from app.api.security import create_api_token
from app.db import DB_SESSION, session_scope
from app.models import Tenant
from app.models.tenant import TENANT_PENDING
from app.modules.auth.schemas import Done, ForgotRequest, ResetRequest, SignInWays, SignupRequest
from app.modules.auth.service import AuthService, CodeNeeded, LinkGone
from app.routes.deps import get_auth_service
from app.services.account_mail import new_account_waits
from app.services.outbox import Outbox
from app.services.sign_in_limits import SignInLimits, WrongSecret

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["api"])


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
    return AuthResponse(token=token, admin=admin_summary(admin))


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
    return AuthResponse(token=token, admin=admin_summary(admin))
