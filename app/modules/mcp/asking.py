"""An AI app wants to connect, and its person is asked first.

The app sends them to the console's ``/connect`` with OAuth's parameters. Until it is known whose
app it is and that the answer may go where it says (``NotVerified`` otherwise), nobody is sent
anywhere. After that, mistakes and "no" go back to the app, as OAuth wants it.
"""

import re
from collections import Counter
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AdminUser
from app.modules.mcp.clients import AiAppClient, NotVerified, describe, is_local, redirect_allowed
from app.modules.mcp.connections import Connections
from app.modules.mcp.oauth import resource
from app.modules.mcp.service import AiAppError, AiAppService, allowed
from app.rate_limit import InMemoryRateLimiter
from app.services.audit import record

May = Literal["look", "change"]
_STORED: dict[May, Literal["read", "full"]] = {"look": "read", "change": "full"}

# As long as their columns.
_LONGEST_CLIENT_ID, _LONGEST_REDIRECT = 500, 2000
_CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")


@dataclass(frozen=True)
class Asked:
    client: AiAppClient
    redirect_uri: str
    challenge: str
    state: str | None
    # OAuth's name for what is wrong, and the same for the person.
    error: str = ""
    problem: str | None = None

    def back(self, **told: str) -> str:
        """The app's address with the answer. What it had there already stays."""
        told |= {"state": self.state} if self.state is not None else {}
        added = urlencode(told | {"iss": get_settings().base_url})
        joined = "&" if urlsplit(self.redirect_uri).query else "?" if "?" not in self.redirect_uri else ""
        return f"{self.redirect_uri}{joined}{added}"

    @property
    def cancel(self) -> str:
        return self.back(error=self.error or "access_denied")

    @property
    def local(self) -> bool:
        return is_local(self.redirect_uri)

    @property
    def goes_to(self) -> str | None:
        """Where the answer goes, when that isn't the app's own website."""
        host = urlsplit(self.redirect_uri).hostname
        return None if host == self.client.host else host


class Asking:
    def __init__(self, session: AsyncSession, person: AdminUser, limiter: InMemoryRateLimiter) -> None:
        self._session = session
        self._person = person
        self._limiter = limiter

    async def read(self, query: str) -> Asked:
        """``query`` is the address's own text, so that a parameter which comes twice is seen."""
        try:
            sent = parse_qsl(query, keep_blank_values=True, max_num_fields=50)
        except ValueError as exc:
            raise NotVerified("Tetra can't read which app this is.") from exc
        fields, times = dict(sent), Counter(name for name, _ in sent)
        client_id, redirect_uri = fields.get("client_id", ""), fields.get("redirect_uri", "")
        if times["client_id"] != 1 or not client_id or len(client_id) > _LONGEST_CLIENT_ID:
            raise NotVerified("This link doesn't say clearly which app wants to connect.")
        client = await describe(client_id, self._person.id, self._limiter)
        if (
            times["redirect_uri"] != 1 or len(redirect_uri) > _LONGEST_REDIRECT
            or not redirect_allowed(client, redirect_uri)
        ):
            raise NotVerified(
                f"{client.name} wants the answer at an address that it doesn't give as its own."
            )
        error, problem = _mistake(fields, times)
        return Asked(
            client, redirect_uri, fields.get("code_challenge", ""),
            fields.get("state") if times["state"] == 1 else None, error, problem,
        )

    async def choices(self) -> list[May]:
        may = await allowed(self._session, "full", self._person.tenant_id)
        return ["look", "change"] if may == "full" else ["look"]

    async def free_name(self, asked: Asked) -> str:
        return await Connections(self._session).free_name(self._person, asked.client.name)

    async def approve(self, query: str, *, person_id: str, name: str, may: May) -> str:
        """The person said yes. The address to send them back to, with a code for the app."""
        if person_id != self._person.id:
            raise AiAppError("You are signed in as somebody else now. Reload the page.", 409)
        asked = await self.read(query)
        if asked.problem:
            raise AiAppError(asked.problem, 400)
        if may not in await self.choices():
            raise AiAppError("Your team lets AI apps only look.", 409)
        name = await AiAppService(self._session, self._person).unused_name(name)
        code = await Connections(self._session).start(
            self._person, client_id=asked.client.client_id, name=name, scope=_STORED[may],
            redirect_uri=asked.redirect_uri, challenge=asked.challenge,
        )
        rights = "may change" if may == "change" else "only looks"
        record(self._session, self._person, "mcp.connect", name, f"{rights}, {asked.client.host}")
        return asked.back(code=code)


def _mistake(fields: dict[str, str], times: Counter[str]) -> tuple[str, str | None]:
    """The first thing that is wrong with a request whose app is known."""
    if any(count > 1 for count in times.values()):
        return "invalid_request", "The app sent something twice, so Tetra can't tell what it means."
    kind = fields.get("response_type", "")
    if kind != "code":
        said = "The app asks for a way of connecting that Tetra doesn't have."
        return "unsupported_response_type" if kind else "invalid_request", said
    if fields.get("response_mode", "query") != "query":
        return "invalid_request", "The app wants its answer in a way that Tetra doesn't have."
    if fields.get("code_challenge_method") != "S256" or not _CHALLENGE.fullmatch(fields.get("code_challenge", "")):
        return "invalid_request", "The app didn't send the proof that keeps this connection safe."
    if fields.get("resource", resource()) != resource():
        return "invalid_target", "The app wants to connect to another address than this one."
    return "", None
