"""`/api/v1/auth`: signing in, signing up, and a new password."""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.api.answers import AdminSummary, AuthResponse, admin_summary
from app.api.deps import get_current_api_admin
from app.api.security import create_api_token
from app.db import DB_SESSION, session_scope
from app.models import AdminUser
from app.modules.auth.schemas import Done, ForgotRequest, ResetRequest, SignInWays, SignupRequest
from app.modules.auth.service import AuthService, CodeNeeded
from app.modules.auth.signup import sign_up
from app.routes.deps import get_auth_service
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


@router.post("/auth/logout", response_model=Done)
async def api_logout(
    request: Request,
    current_admin: AdminUser = Depends(get_current_api_admin),
    auth_service: AuthService = Depends(get_auth_service),
) -> Done:
    """Writes down that somebody signed out. Their token isn't kept here: whoever holds it forgets it."""
    if getattr(request.state, "by_sign_in", False):  # A key goes on working.
        auth_service.signed_out(current_admin, SignInLimits.of(request).address)
    return Done()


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
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return Done()


@router.post("/auth/signup", response_model=AuthResponse)
async def api_signup(
    request: Request,
    payload: SignupRequest,
    session: AsyncSession = DB_SESSION,
) -> AuthResponse:
    """A new account for somebody without one. Open to everybody, and it waits for a platform admin."""
    settings = request.state.settings
    admin = await sign_up(
        session, settings, request.app.state.rate_limiter, payload,
        request.client.host if request.client else "unknown",
    )
    if admin is None:
        # The email has an account already. The answer looks like a good one, but opens nothing.
        nobody = AdminSummary(
            id="", email="", full_name="", is_active=False, tenant_id="", tenant_slug="", tenant_name=""
        )
        return AuthResponse(token="", admin=nobody)
    return AuthResponse(token=create_api_token(settings, admin), admin=admin_summary(admin))
