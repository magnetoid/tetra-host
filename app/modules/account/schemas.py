"""What `/api/v1/account` takes and answers."""

from pydantic import BaseModel, Field

from app.api.answers import AdminSummary


class MeSummary(AdminSummary):
    """The signed-in person's own account."""

    # A data: address, empty for none.
    photo: str = ""
    last_login_at: str = ""


class AccountUpdateRequest(BaseModel):
    full_name: str = Field(..., max_length=255)
    email: str
    # Only needed for another email.
    current_password: str = ""


class PhotoRequest(BaseModel):
    # A small PNG, JPEG or WebP as a data: address. Empty removes the photo.
    photo: str


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str


class PasswordChangeResponse(BaseModel):
    ok: bool = True
    # A new password ends every sign-in. Whoever changed it signed in goes on with this one. Empty
    # for an API key, which goes on by itself.
    token: str = ""


class ApiTokenSummary(BaseModel):
    """A personal API token (no secret — the plaintext is shown only at creation)."""

    id: str
    name: str
    scope: str = "full"  # full | read
    prefix: str
    created_at: str
    last_used_at: str = ""
    expires_at: str = ""


class ApiTokenCreated(ApiTokenSummary):
    """Creation response — carries the plaintext ``token`` exactly once."""

    token: str


class CreateApiTokenRequest(BaseModel):
    name: str
    # A read-only token may only perform GET/HEAD requests (least privilege).
    read_only: bool = False
    expires_in_days: int | None = None


class NotificationChannelSummary(BaseModel):
    """An outbound webhook notification channel (no secret in list responses)."""

    id: str
    name: str
    url: str
    events: str = "*"
    enabled: bool = True
    created_at: str
    last_delivered_at: str = ""
    last_status: str = ""


class NotificationChannelCreated(NotificationChannelSummary):
    """Creation response — carries the shared HMAC ``secret`` once (for the receiver)."""

    secret: str


class CreateNotificationChannelRequest(BaseModel):
    name: str
    url: str
    events: str = "*"


class NotificationTestResult(BaseModel):
    ok: bool
    status: str


class TwoFactorStatus(BaseModel):
    """Whether the current admin has TOTP two-factor auth enabled."""

    enabled: bool
    backup_codes_remaining: int = 0


class TwoFactorSetupResponse(BaseModel):
    """Provisioning material for enrolling an authenticator app (shown during setup)."""

    secret: str
    otpauth_uri: str


class TwoFactorEnableRequest(BaseModel):
    code: str


class TwoFactorEnableResponse(BaseModel):
    """One-time recovery codes, returned exactly once when 2FA is switched on."""

    backup_codes: list[str]


class TwoFactorDisableRequest(BaseModel):
    password: str
