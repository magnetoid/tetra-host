"""Who is asking, and what they may do: the dependencies of every `/api/v1` route."""

from collections.abc import Awaitable, Callable
from typing import Any, Literal, TypeVar

from fastapi import Depends, Header, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.api.security import read_api_token
from app.config import Settings, get_settings
from app.db import DB_SESSION
from app.models import AdminUser, ApiToken
from app.models.admin import ROLE_OWNER, ROLE_PLATFORM_ADMIN
from app.models.api_token import KIND_MCP
from app.models.team import MANAGERS_ONLY, TEAM_MANAGERS
from app.models.tenant import TENANT_ACTIVE
from app.modules.auth.service import AuthService
from app.services.api_tokens import ApiTokenService, looks_like_personal_token
from app.services.password_mark import signed_in_since
from app.services.plugin_state import PLATFORM, PluginStateService
from app.services.reach import ensure_may, reach_of

# Set in the scope of a request that the panel makes to itself for an AI app, to the id of the
# app's key. A scope isn't part of what comes over the network, so nobody outside can set it.
AI_APP = "tetra.ai_app"

NOT_VALID = "Invalid session token."

Endpoint = TypeVar("Endpoint", bound=Callable[..., Any])


async def enforce_key_limit(request: Request, response: Response, token_id: str) -> None:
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
    session: AsyncSession = DB_SESSION,
    authorization: str | None = Header(default=None),
) -> AdminUser:
    if AI_APP in request.scope:
        return await _person_of_ai_app(request, session)
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")

    token = authorization.removeprefix("Bearer ").strip()
    # Personal API tokens (tetra_…) are stored, revocable rows; the stateless
    # login-minted signed token is the fallback (backward compatible).
    admin_id: str | None = None
    mark: str | None = None
    if looks_like_personal_token(token):
        api_token = await ApiTokenService(session).authenticate(token)
        if api_token is not None:
            await enforce_key_limit(request, response, api_token.id)
            _refuse_changes_if_read_only(request, api_token)
            admin_id = api_token.admin_user_id
    else:
        payload = read_api_token(
            request.state.settings,
            token,
            max_age_seconds=request.state.settings.session_max_age_seconds,
        )
        if payload:
            admin_id, mark = payload.get("admin_user_id"), payload.get("password_mark")
            request.state.by_sign_in = True
    if not admin_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=NOT_VALID)

    auth_service = AuthService(session)
    admin = await auth_service.get_admin_by_id(admin_id)
    if admin is None or not admin.is_active or not signed_in_since(admin, mark):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin session is no longer valid.")
    _refuse_changes_of_a_stopped_team(request, admin)
    await ensure_may(request, session, admin)
    return admin


async def _person_of_ai_app(request: Request, session: AsyncSession) -> AdminUser:
    """The person an AI app acts for. Its key, its person and whether AI apps are on are checked
    again for every request it leads to, so what was true a moment ago doesn't count.

    Platform staff act as an owner of their own team here: an AI never gets the platform's rights,
    because what it reads can mislead it. ``TenantResourceFilter`` does the same for their team."""
    key = await ApiTokenService(session, KIND_MCP).valid(request.scope[AI_APP])
    person = await ai_app_person(session, key)
    if key is None or person is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=NOT_VALID)
    await PluginStateService(session, request.state.settings).ensure_on("mcp", person.tenant_id)
    if person.role == ROLE_PLATFORM_ADMIN:
        # Not a change of the person: this value is never written to the database.
        set_committed_value(person, "role", ROLE_OWNER)
    _refuse_changes_if_read_only(request, key)
    _refuse_changes_of_a_stopped_team(request, person)
    await ensure_may(request, session, person)
    return person


async def ai_app_person(session: AsyncSession, key: ApiToken | None) -> AdminUser | None:
    """Whose key it is, while they are in the team they made it in."""
    if key is None:
        return None
    person = await AuthService(session).get_admin_by_id(key.admin_user_id)
    if person is None or not person.is_active or person.tenant_id != key.tenant_id:
        return None
    return person


def only_asks(endpoint: Endpoint) -> Endpoint:
    """For a route that is a question although it is a POST, such as one with an address that doesn't
    belong in a log: whoever may only look may ask it. Goes under the ``@router`` line."""
    endpoint.only_asks = True
    return endpoint


def _refuse_changes_if_read_only(request: Request, key: ApiToken) -> None:
    """Least privilege: only a token that is known to allow changes may make them. Any may ask, also where
    a question is a POST."""
    if key.scope == "full" or getattr(request.scope.get("endpoint"), "only_asks", False):
        return
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="This API token is read-only."
        )


def _refuse_changes_of_a_stopped_team(request: Request, admin: AdminUser) -> None:
    if (
        admin.role != ROLE_PLATFORM_ADMIN
        and request.method in {"POST", "PUT", "PATCH", "DELETE"}
        and not (admin.tenant is not None and admin.tenant.status == TENANT_ACTIVE)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant is not active.")


async def require_sign_in(
    request: Request, current_admin: AdminUser = Depends(get_current_api_admin)
) -> AdminUser:
    """The person themself, not a key of theirs."""
    if not getattr(request.state, "by_sign_in", False):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sign in to do this.")
    return current_admin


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
    if current_admin.role not in TEAM_MANAGERS:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MANAGERS_ONLY)
    return current_admin


async def require_mail_keeper(
    request: Request, current_admin: AdminUser = Depends(get_current_api_admin)
) -> AdminUser:
    """Who may change mailboxes and forwarding: owners and admins, members who look after the account's
    mail, and those who were given the mail of a project. For them ``MailService`` checks the domain."""
    given = not reach_of(request).everything  # Without mail of a project they don't get this far.
    if current_admin.role not in TEAM_MANAGERS and not given and not current_admin.looks_after_mail:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MANAGERS_ONLY)
    return current_admin


def get_plugin_state(
    session: AsyncSession = DB_SESSION, settings: Settings = Depends(get_settings)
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
