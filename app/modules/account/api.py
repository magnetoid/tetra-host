"""`/api/v1/account` and `/auth/me`: the signed-in person's own account: profile, password, second step,
API keys, and where their team is told of things."""

import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import admin_summary, when
from app.api.deps import get_current_api_admin
from app.api.security import create_api_token
from app.db import DB_SESSION
from app.models import AdminUser, ApiToken
from app.models.audit import AuditEvent
from app.modules.account.schemas import (
    AccountUpdateRequest,
    ApiTokenCreated,
    ApiTokenSummary,
    CreateApiTokenRequest,
    CreateNotificationChannelRequest,
    MeSummary,
    NotificationChannelCreated,
    NotificationChannelSummary,
    NotificationTestResult,
    PasswordChangeRequest,
    PasswordChangeResponse,
    PhotoRequest,
    TwoFactorDisableRequest,
    TwoFactorEnableRequest,
    TwoFactorEnableResponse,
    TwoFactorSetupResponse,
    TwoFactorStatus,
)
from app.modules.auth.service import AuthService
from app.services.api_tokens import ApiTokenService
from app.services.notifications import TEST_EVENT, NotificationService
from app.services.photos import checked_photo
from app.services.sign_in_limits import SignInLimits
from app.services.web_address import is_web_address

router = APIRouter(prefix="/api/v1", tags=["api"])


def _me_summary(admin: AdminUser) -> MeSummary:
    return MeSummary(
        **admin_summary(admin).model_dump(),
        photo=admin.photo or "",
        last_login_at=when(admin.last_login_at),
    )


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


def _api_token_summary(row: ApiToken) -> ApiTokenSummary:
    return ApiTokenSummary(
        id=row.id,
        name=row.name,
        scope=row.scope,
        prefix=row.prefix,
        created_at=when(row.created_at),
        last_used_at=when(row.last_used_at),
        expires_at=when(row.expires_at),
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
        created_at=when(channel.created_at),
        last_delivered_at=when(channel.last_delivered_at),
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
