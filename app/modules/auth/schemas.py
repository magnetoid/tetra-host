from pydantic import BaseModel, ConfigDict, Field, field_validator


class LoginFormData(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str
    password: str
    csrf_token: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        if "@" not in value or "." not in value.split("@")[-1]:
            msg = "Enter a valid email address."
            raise ValueError(msg)
        return value.lower()

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if len(value) < 8:
            msg = "Password must be at least 8 characters long."
            raise ValueError(msg)
        return value

    @field_validator("csrf_token")
    @classmethod
    def validate_csrf_token(cls, value: str) -> str:
        if not value:
            msg = "Missing CSRF token."
            raise ValueError(msg)
        return value


class SignInWays(BaseModel):
    # The panel can mail a link for a new password.
    forgot: bool


class ForgotRequest(BaseModel):
    email: str = Field(max_length=320)


class ResetRequest(BaseModel):
    # The part of the link after the #.
    token: str = Field(max_length=200)
    password: str = Field(max_length=1024)


class Done(BaseModel):
    ok: bool = True


class SignupRequest(BaseModel):
    """Public signup payload — ONLY these three fields are accepted.

    Role, plan_id, status, tenant_id, and is_platform_scope are NEVER accepted
    from the client; the service sets them server-side.

    Field max_lengths turn oversized payloads into 422s (Pydantic) instead of
    DB-layer 500s. The password lower bound (>= 10 chars) is enforced server-side
    by validate_password; the Field bound here is only an upper cap.
    """

    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=200)
    org_name: str = Field(..., min_length=1, max_length=120)
