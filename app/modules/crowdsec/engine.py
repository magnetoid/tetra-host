"""CrowdSec itself: how it is started, and how it is talked to.

It runs as a stack of the panel's own. It gets neither Docker nor a folder of the server, answers on
this machine only, and has no connection to CrowdSec's own service, so nothing about visitors leaves the
server. It only says who attacks. There is nothing that would keep anybody out.
"""

from typing import Any

import httpx
import yaml

from app.config import Settings
from app.services.http import request_json, request_text

IMAGE = "crowdsecurity/crowdsec:v1.8.3"
STACK = "tetra-crowdsec"
# How the panel signs in to it.
MACHINE = "tetra"
KEY_HEADER = "X-Feed-Key"
_LOG_PATH = "/log"
_MEMORY = "512m"

# The image has its own start. What the log looks like has to be there before that.
_START = (
    "mkdir -p /etc/crowdsec/acquis.d"
    " && printf '%s' \"$TETRA_LOG\" > /etc/crowdsec/acquis.d/tetra.yaml"
    " && exec /bin/bash /docker_start.sh"
)


def stack(settings: Settings, password: str, feed_key: str) -> str:
    log = yaml.safe_dump({
        "source": "http", "listen_addr": "0.0.0.0:8081", "path": _LOG_PATH,
        "auth_type": "headers", "headers": {KEY_HEADER: feed_key},
        # A minute arrives at once. Without this it would take all of it for the same moment.
        "use_time_machine": True,
        "labels": {"type": "caddy"},
    }, sort_keys=False)

    def plain(text: str) -> str:
        return text.replace("$", "$$")  # Compose reads a single one as a variable.

    return yaml.safe_dump({
        "services": {
            "crowdsec": {
                "image": IMAGE,
                "restart": "unless-stopped",
                "entrypoint": ["/bin/bash", "-c"],
                "command": [plain(_START)],
                "environment": {
                    "AGENT_USERNAME": MACHINE, "AGENT_PASSWORD": plain(password),
                    "COLLECTIONS": "crowdsecurity/caddy", "DISABLE_ONLINE_API": "true",
                    "TETRA_LOG": plain(log),
                },
                "ports": [
                    f"127.0.0.1:{settings.crowdsec_port}:8080", f"127.0.0.1:{settings.crowdsec_log_port}:8081",
                ],
                "volumes": ["config:/etc/crowdsec", "data:/var/lib/crowdsec/data"],
                "mem_limit": _MEMORY, "pids_limit": 512,
                "security_opt": ["no-new-privileges:true"],
                "logging": {"driver": "json-file", "options": {"max-size": "10m", "max-file": "2"}},
            },
        },
        "volumes": {"config": {}, "data": {}},
    }, sort_keys=False)


class CrowdSec:
    """Talks to the one that runs. Raises ``ProviderAPIError`` when it doesn't answer."""

    def __init__(self, settings: Settings, password: str, feed_key: str, transport: Any = None) -> None:
        self._log = f"http://127.0.0.1:{settings.crowdsec_log_port}{_LOG_PATH}"
        self._api = f"http://127.0.0.1:{settings.crowdsec_port}/v1"
        self._password = password
        self._key = {KEY_HEADER: feed_key}
        self._transport = transport

    async def _ask(self, method: str, url: str, *, ask: Any = request_json, **more: Any) -> Any:
        # The server's proxy settings are for what is outside.
        async with httpx.AsyncClient(transport=self._transport, timeout=30, trust_env=False) as client:
            return await ask(
                client, service="CrowdSec", method=method, url=url, max_attempts=1, **more
            )

    async def feed(self, lines: list[str]) -> None:
        body = "\n".join(lines).encode()
        # It answers with a plain OK.
        await self._ask(
            "POST", self._log, ask=request_text, content=body,
            headers={**self._key, "Content-Type": "application/x-ndjson"},
        )

    async def attacks_since(self, seconds: int) -> list[dict[str, Any]]:
        """Those that began in the last so many seconds."""
        signed_in = await self._ask(
            "POST", f"{self._api}/watchers/login",
            json_body={"machine_id": MACHINE, "password": self._password, "scenarios": []},
        )
        found = await self._ask(
            "GET", f"{self._api}/alerts", headers={"Authorization": f"Bearer {signed_in['token']}"},
            # Without a limit it gives only the last 100.
            params={"since": f"{seconds}s", "limit": 0, "with_decisions": "false"},
        )
        return found or []
