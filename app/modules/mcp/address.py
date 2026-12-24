"""`POST /mcp`: where people's own AI apps connect (MCP over Streamable HTTP).

Each question is answered on its own, as plain JSON and without sessions. A tool reaches the panel
through the panel's own API, asked from inside: the key's id goes along where nobody outside can
put it, and ``get_current_api_admin`` checks the key, its person and their team again. So roles,
teams, plugins and limits are decided where they always are.
"""

import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from urllib.parse import urlsplit
from weakref import WeakValueDictionary

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from app.api.deps import AI_APP, ai_app_person, enforce_key_limit
from app.config import get_settings
from app.db import session_scope
from app.models.api_token import KIND_MCP
from app.models.audit import through
from app.services.api_tokens import ApiTokenService
from app.services.plugin_settings import plugin_settings
from app.services.plugin_state import PluginStateService
from tetra_cli.client import TetraClient
from tetra_cli.mcp import PROTOCOL_VERSIONS, MCPServer

router = APIRouter()

# The tools wait in threads of their own. In the shared ones they could take every place, and what
# they wait for needs a place there too.
_tools = ThreadPoolExecutor(max_workers=16, thread_name_prefix="mcp")
# How many of those one person may have at a time. The rest of their questions wait.
_AT_ONCE = 4
_places: WeakValueDictionary[str, asyncio.Semaphore] = WeakValueDictionary()
# AI apps give up at about a minute. The work itself goes on.
_LONGEST_WAIT = 120

_HOST = re.compile(r"[\w.-]+(:\d+)?|\[[\da-f:]+\](:\d+)?", re.ASCII | re.IGNORECASE)

_ONLY_LOOKS = (
    "This key may only look. To allow changes, the person makes a new key that may make changes, "
    "on the AI apps page of their Tetra account. The team can also have set that AI apps only look."
)


class _Inside(httpx.BaseTransport):
    """Carries a tool's request to the panel's own API, without the network."""

    def __init__(self, app, loop: asyncio.AbstractEventLoop, key_id: str, name: str) -> None:
        async def as_ai_app(scope, receive, send) -> None:
            await app({**scope, AI_APP: key_id}, receive, send)

        self._api = httpx.ASGITransport(app=as_ai_app, raise_app_exceptions=False)
        self._loop = loop
        self._name = name

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        asked = asyncio.run_coroutine_threadsafe(self._ask(request), self._loop)
        try:
            return asked.result(_LONGEST_WAIT)
        except TimeoutError as exc:
            raise httpx.ReadTimeout("no answer yet", request=request) from exc

    async def _ask(self, request: httpx.Request) -> httpx.Response:
        # This is a task of its own, so the mark ends with it.
        through.set(self._name)
        request.headers["accept-encoding"] = "identity"
        answer = await self._api.handle_async_request(request)
        return httpx.Response(
            answer.status_code, headers=answer.headers, content=await answer.aread()
        )


@router.post("/mcp", include_in_schema=False)
async def mcp(request: Request) -> Response:
    _refuse_other_websites(request)
    key_id, name, changes, person_id = await _who(request)
    counted = Response()
    await enforce_key_limit(request, counted, key_id)

    version = request.headers.get("mcp-protocol-version")
    if version and version not in PROTOCOL_VERSIONS:
        # Without an error code of MCP on purpose: it makes newer clients use `initialize`.
        return JSONResponse(
            {"detail": f"This server speaks MCP {', '.join(PROTOCOL_VERSIONS)}."}, status_code=400
        )
    try:
        message = json.loads(await request.body())
    except ValueError:
        return _refused(-32700, "Parse error")
    if not isinstance(message, dict):
        return _refused(-32600, "Send one message at a time.")

    loop = asyncio.get_running_loop()
    client = TetraClient(
        _address_inside(request.headers.get("host", "")),
        transport=_Inside(request.app, loop, key_id, name),
    )
    server = MCPServer(client, allow_writes=changes, refusal=_ONLY_LOOKS)
    if message.get("method") == "tools/call":
        async with _places.setdefault(person_id, asyncio.Semaphore(_AT_ONCE)):
            answer = await loop.run_in_executor(
                _tools, copy_context().run, server.handle_message, message
            )
    else:
        answer = server.handle_message(message)
    headers = dict(counted.headers)
    headers.pop("content-length", None)
    if answer is None:
        return Response(status_code=status.HTTP_202_ACCEPTED, headers=headers)
    return JSONResponse(answer, headers=headers)


def _address_inside(host: str) -> str:
    """What the tools' paths are added to. More than a host would change which path that is."""
    if not _HOST.fullmatch(host):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid host.")
    return f"https://{host}"


async def _who(request: Request) -> tuple[str, str, bool, str]:
    """The key's id and name, whether it may change things, and the person's id. The session is
    closed before any tool runs: SQLite lets one write at a time, and the tool writes in a session
    of its own."""
    scheme, _, secret = request.headers.get("authorization", "").partition(" ")
    async with session_scope() as session:
        key = None
        if scheme.lower() == "bearer" and secret.strip():
            key = await ApiTokenService(session, KIND_MCP).authenticate(secret.strip())
        person = await ai_app_person(session, key)
        if key is None or person is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="This key doesn't work. Make a new one on the AI apps page of your account.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        await PluginStateService(session, get_settings()).ensure_on("mcp", person.tenant_id)
        chosen = await plugin_settings(session, "mcp", person.tenant_id)
        return key.id, key.name, key.scope == "full" and chosen["changes"] == "yes", person.id


def _refuse_other_websites(request: Request) -> None:
    """A page of another website must not use the person's browser to get here."""
    origin = request.headers.get("origin")
    if origin is None:
        return
    ours = {urlsplit(get_settings().base_url).netloc, request.headers.get("host", "")}
    if urlsplit(origin).netloc not in ours - {""}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not from this website.")


def _refused(code: int, message: str) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}}, status_code=400
    )
