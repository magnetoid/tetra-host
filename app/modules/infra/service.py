"""The platform's own servers at Hetzner."""

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AdminUser
from app.modules.infra.schemas import (
    InfraServerCreated,
    InfraServerCreateRequest,
    InfraServerSummary,
)
from app.services.audit import record
from app.services.hetzner import (
    DEFAULT_CLOUD_INIT,
    HetznerClient,
    mailcow_cloud_init,
    normalize_server,
)
from app.services.http import ProviderAPIError
from app.services.refusals import Refused

# Mailcow wants at least 6 GB of memory. This one has 8.
MAIL_HOST_SERVER_TYPE = "cx32"


class InfraService:
    def __init__(self, request: Request) -> None:
        self.client = HetznerClient.from_settings(
            http_client=request.app.state.http_client, cache=request.app.state.cache
        )

    async def servers(self) -> list[InfraServerSummary]:
        if not self.client.is_configured():
            return []
        return [_out(server) for server in await self.client.list_servers()]

    async def create(
        self, wanted: InfraServerCreateRequest, session: AsyncSession, by: AdminUser
    ) -> InfraServerCreated:
        """A new server, which costs money. It sets itself up after the start, and that isn't
        waited for: Mailcow takes about 15 minutes."""
        self._may_change()
        settings = get_settings()
        role = (wanted.role or "docker").strip().lower()
        if role not in {"docker", "mail"}:
            raise Refused("role must be 'docker' or 'mail'.", 422)
        user_data, server_type = DEFAULT_CLOUD_INIT, settings.hetzner_server_type
        if role == "mail":
            hostname = wanted.mail_hostname.strip().lower()
            # Other mail servers look this name up.
            if hostname.count(".") < 2:
                raise Refused("role 'mail' requires a FQDN mail_hostname like mail.example.com.", 422)
            user_data, server_type = mailcow_cloud_init(hostname), MAIL_HOST_SERVER_TYPE
        made = await self.client.create_server(
            name=wanted.name.strip(),
            server_type=wanted.server_type or server_type,
            image=wanted.image or settings.hetzner_image,
            location=wanted.location or settings.hetzner_location,
            user_data=user_data,
            labels={"managed-by": "tetra", "role": role},
        )
        server = _out(normalize_server(made.get("server") or {}))
        # It is there and costs money from now on, however the wait for it ends. The wait is long, so
        # nothing is held open through it.
        record(session, by, "server.create", server.name, f"{server.server_type}, {role}")
        await session.commit()
        action = made.get("action") or {}
        state = str(action.get("status") or "")
        if action.get("id"):
            state = await self.client.wait_action(int(action["id"]), max_seconds=120.0)
        return InfraServerCreated(
            server=server,
            action_status=state,
            root_password=str(made.get("root_password") or ""),
        )

    async def delete(self, server_id: int) -> str:
        """Its name, or its number when that can't be told any more."""
        self._may_change()
        try:
            names = {server.id: server.name for server in await self.client.list_servers()}
        except ProviderAPIError:
            names = {}
        await self.client.delete_server(server_id)
        return names.get(server_id) or str(server_id)

    def _may_change(self) -> None:
        if not get_settings().enable_provider_actions:
            raise Refused("Provider actions are disabled.", 403)
        if not self.client.is_configured():
            raise Refused("Hetzner is not configured (HETZNER_API_TOKEN).", 503)


def _out(server) -> InfraServerSummary:
    return InfraServerSummary(
        id=server.id, name=server.name, status=server.status, server_type=server.server_type,
        ipv4=server.ipv4, location=server.location, created=server.created,
    )
