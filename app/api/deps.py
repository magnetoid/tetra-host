"""Who is asking, and what they may do: the dependencies of every `/api/v1` route."""

from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import Depends, Header, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.security import read_api_token
from app.config import Settings, get_settings
from app.db import get_db_session
from app.models import AdminUser
from app.models.admin import ROLE_OWNER, ROLE_PLATFORM_ADMIN
from app.models.team import ROLE_ADMIN
from app.models.tenant import TENANT_ACTIVE
from app.modules.auth.service import AuthService
from app.services.api_tokens import ApiTokenService, looks_like_personal_token
from app.services.plugin_state import PLATFORM, PluginStateService


async def _enforce_api_token_rate_limit(request: Request, response: Response, token_id: str) -> None:
    """Sliding-window request cap per personal API token (never touches session auth).

    Sets standard ``X-RateLimit-*`` headers and raises 429 (with ``Retry-After``)
    when the per-minute limit is exceeded. Disabled when the limit is 0.
    """
    limit = request.state.settings.api_rate_limit_per_minute
    if limit <= 0:
        return
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is None:
        return
    decision = await limiter.check(f"apitoken:{token_id}", limit, 60)
    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(decision.remaining)
    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="API rate limit exceeded — slow down.",
            headers={
                "Retry-After": str(decision.retry_after_seconds),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )


async def get_current_api_admin(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db_session),
    authorization: str | None = Header(default=None),
) -> AdminUser:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")

    token = authorization.removeprefix("Bearer ").strip()
    # Personal API tokens (tetra_…) are stored, revocable rows; the stateless
    # login-minted signed token is the fallback (backward compatible).
    admin_id: str | None = None
    if looks_like_personal_token(token):
        api_token = await ApiTokenService(session).authenticate(token)
        if api_token is not None:
            await _enforce_api_token_rate_limit(request, response, api_token.id)
            # Least-privilege: a read-only token may not perform state changes.
            if api_token.scope == "read" and request.method not in {"GET", "HEAD", "OPTIONS"}:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="This API token is read-only.",
                )
            admin_id = api_token.admin_user_id
    else:
        payload = read_api_token(
            request.state.settings,
            token,
            max_age_seconds=request.state.settings.session_max_age_seconds,
        )
        admin_id = payload.get("admin_user_id") if payload else None
    if not admin_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session token.")

    auth_service = AuthService(session)
    admin = await auth_service.get_admin_by_id(admin_id)
    if admin is None or not admin.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin session is no longer valid.")
    if (
        admin.role != ROLE_PLATFORM_ADMIN
        and request.method in {"POST", "PUT", "PATCH", "DELETE"}
        and not (admin.tenant is not None and admin.tenant.status == TENANT_ACTIVE)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant is not active.")
    return admin


async def require_platform_admin(current_admin: AdminUser = Depends(get_current_api_admin)) -> AdminUser:
    if current_admin.role != ROLE_PLATFORM_ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Platform admin only.")
    return current_admin


async def require_tenant_owner(current_admin: AdminUser = Depends(get_current_api_admin)) -> AdminUser:
    """Team-management writes (invite/revoke/role/remove) are owner-gated.
    Platform admins pass through for cross-tenant support."""
    if current_admin.role not in {ROLE_OWNER, ROLE_PLATFORM_ADMIN}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the tenant owner can manage the team.",
        )
    return current_admin


async def require_team_manager(current_admin: AdminUser = Depends(get_current_api_admin)) -> AdminUser:
    """Owners and admins of a team, and platform admins."""
    if current_admin.role not in {ROLE_OWNER, ROLE_ADMIN, ROLE_PLATFORM_ADMIN}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owners and admins can change plugins.",
        )
    return current_admin


def get_plugin_state(
    session: AsyncSession = Depends(get_db_session), settings: Settings = Depends(get_settings)
) -> PluginStateService:
    return PluginStateService(session, settings)


def require_plugin(
    key: str, *, level: Literal["team", "platform"] = "team"
) -> Callable[..., Awaitable[None]]:
    """A dependency for every route of a plugin: answers 404 when it is off.

    ``platform`` is for the work of platform admins, so that what their own team switched off
    doesn't lock them out of it. Runs after the sign-in check, so strangers learn nothing.
    """

    async def guard(
        current_admin: AdminUser = Depends(get_current_api_admin),
        state: PluginStateService = Depends(get_plugin_state),
    ) -> None:
        await state.ensure_on(key, PLATFORM if level == "platform" else current_admin.tenant_id)

    return guard
