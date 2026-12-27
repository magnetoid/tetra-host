"""The keys that a person makes for their AI apps, one for each."""

from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, ApiToken
from app.models.api_token import KIND_MCP
from app.services.api_tokens import ApiTokenService, CreatedToken, has_expired
from app.services.audit import record
from app.services.plugin_settings import plugin_settings

LONGEST_NAME = 60


class AiAppError(Exception):
    """A refusal. ``message`` is ready to show."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


async def allowed(session: AsyncSession, scope: str, tenant_id: str) -> Literal["read", "full"]:
    """What an AI app may do: the stricter of what its person and their team allow. A scope that
    isn't known here only looks."""
    if scope == "full" and (await plugin_settings(session, "mcp", tenant_id))["changes"] == "yes":
        return "full"
    return "read"


class AiAppService:
    def __init__(self, session: AsyncSession, admin: AdminUser) -> None:
        self.session = session
        self.admin = admin
        self.keys = ApiTokenService(session, KIND_MCP)

    async def connected(self) -> list[ApiToken]:
        return await self.keys.list_for_admin(self.admin)

    async def unused_name(self, name: str) -> str:
        """The name tidied up. One that ran out gives its name to the new one."""
        name = " ".join(name.split())
        if not name or len(name) > LONGEST_NAME:
            raise AiAppError(f"Enter a name of at most {LONGEST_NAME} characters.", 422)
        for key in await self.connected():
            if key.name.casefold() != name.casefold():
                continue
            if not has_expired(key):
                raise AiAppError(f"You already have an AI app called {name}. Use another name.", 409)
            key.revoked = True
        return name

    async def connect(self, name: str, *, changes: bool, days: int) -> CreatedToken:
        if changes and await allowed(self.session, "full", self.admin.tenant_id) != "full":
            raise AiAppError("Your team lets AI apps only look.", 409)
        name = await self.unused_name(name)
        made = await self.keys.create(
            admin=self.admin, name=name, scope="full" if changes else "read", expires_in_days=days
        )
        record(
            self.session, self.admin, "mcp.connect", name, "may change" if changes else "only looks"
        )
        return made

    async def disconnect(self, key_id: str) -> None:
        key = await self.keys.revoke(self.admin, key_id)
        if key is None:
            raise AiAppError("AI app not found.", 404)
        record(self.session, self.admin, "mcp.disconnect", key.name)
