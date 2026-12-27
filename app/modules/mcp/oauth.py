"""Where AI apps sign in (OAuth 2.1): what the panel says about itself, and codes and refresh
tokens for access tokens. Asking the person is the console's part, at ``/connect``.

All of it answers 404 until ``CONSOLE_URL`` is set, because there is nowhere to ask.
"""

from urllib.parse import parse_qsl, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import session_scope
from app.modules.mcp.connections import CHANGES, LOOKS, Connections, InvalidGrant, Paused

_FORM = "application/x-www-form-urlencoded"
_ABOUT_THE_ADDRESS = "/.well-known/oauth-protected-resource"


def resource() -> str:
    """The address of AI apps. A token is for it alone."""
    return f"{get_settings().base_url}/mcp"


def is_ours(address: str | None) -> bool:
    """Whether an app means this address. It needn't say, because there is only one."""
    if not address:
        return True
    try:
        sent, ours = urlsplit(address), urlsplit(resource())
    except ValueError:
        return False
    # Capitals make no difference in the scheme, which `urlsplit` knows, and in the host.
    return sent._replace(netloc=sent.netloc.lower()) == ours._replace(netloc=ours.netloc.lower())


def sign_in_works() -> bool:
    return bool(get_settings().console_url)


def where_to_sign_in() -> str:
    """For ``WWW-Authenticate``. "" when only keys work."""
    if not sign_in_works():
        return ""
    return f'resource_metadata="{get_settings().base_url}{_ABOUT_THE_ADDRESS}/mcp"'


def only_with_sign_in() -> None:
    if not sign_in_works():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


router = APIRouter(include_in_schema=False, dependencies=[Depends(only_with_sign_in)])


class _Refused(Exception):
    def __init__(self, error: str, description: str) -> None:
        super().__init__(error)
        self.error = error
        self.description = description


@router.get(_ABOUT_THE_ADDRESS)
@router.get(f"{_ABOUT_THE_ADDRESS}/mcp")
async def about_the_address() -> dict:
    return {
        "resource": resource(),
        "authorization_servers": [get_settings().base_url],
        "scopes_supported": [LOOKS, CHANGES],
        "bearer_methods_supported": ["header"],
        "resource_name": "Tetra",
    }


@router.get("/.well-known/oauth-authorization-server")
async def about_signing_in() -> dict:
    settings = get_settings()
    return {
        "issuer": settings.base_url,
        "authorization_endpoint": f"{settings.console_url}/connect",
        "token_endpoint": f"{settings.base_url}/oauth/token",
        "revocation_endpoint": f"{settings.base_url}/oauth/revoke",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        # `offline_access` is only so that an app which looks for it asks for a refresh token.
        "scopes_supported": [LOOKS, CHANGES, "offline_access"],
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
    }


@router.post("/oauth/token")
async def token(request: Request) -> JSONResponse:
    try:
        fields = await _fields(request)
        kind = _needed(fields, "grant_type")
        if kind not in ("authorization_code", "refresh_token"):
            raise _Refused("unsupported_grant_type", "Use authorization_code or refresh_token.")
        client_id = _needed(fields, "client_id")
        if not is_ours(fields.get("resource")):
            raise _Refused("invalid_target", f"Tokens are only for {resource()}.")
        async with session_scope() as session:
            connections = Connections(session)
            if kind == "refresh_token":
                tokens = await connections.refresh(_needed(fields, "refresh_token"), client_id=client_id)
            else:
                tokens = await connections.redeem(
                    _needed(fields, "code"), client_id=client_id,
                    redirect_uri=fields.get("redirect_uri"), verifier=_needed(fields, "code_verifier"),
                )
    except _Refused as exc:
        return _answer({"error": exc.error, "error_description": exc.description}, 400)
    except InvalidGrant:
        said = "This code or token doesn't work any more. Ask the person to connect again."
        return _answer({"error": "invalid_grant", "error_description": said}, 400)
    except Paused:
        said = "AI apps are switched off for now. The connection stays, so try again later."
        return _answer(
            {"error": "temporarily_unavailable", "error_description": said}, 503, {"Retry-After": "300"}
        )
    return _answer({
        "access_token": tokens.access, "token_type": "Bearer", "expires_in": tokens.expires_in,
        "refresh_token": tokens.refresh, "scope": tokens.scope,
    })


@router.post("/oauth/revoke")
async def revoke(request: Request) -> JSONResponse:
    """Always 200: whoever asks learns nothing about a token that isn't theirs."""
    try:
        fields = await _fields(request)
    except _Refused:
        return _answer({})
    if "token" in fields and "client_id" in fields:
        async with session_scope() as session:
            await Connections(session).end(fields["token"], client_id=fields["client_id"])
    return _answer({})


async def _fields(request: Request) -> dict[str, str]:
    """What was sent, without what is empty, as OAuth wants it."""
    kind = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if kind != _FORM:
        raise _Refused("invalid_request", f"Send it as {_FORM}.")
    try:
        sent = parse_qsl((await request.body()).decode(), errors="strict", max_num_fields=30)
    except ValueError as exc:
        raise _Refused("invalid_request", "This can't be read.") from exc
    fields = dict(sent)
    if len(fields) != len(sent):
        raise _Refused("invalid_request", "Send every field once.")
    return fields


def _needed(fields: dict[str, str], name: str) -> str:
    if name not in fields:
        raise _Refused("invalid_request", f"{name} is missing.")
    return fields[name]


def _answer(body: dict, status_code: int = 200, headers: dict[str, str] | None = None) -> JSONResponse:
    never_kept = {"Cache-Control": "no-store", "Pragma": "no-cache"}
    return JSONResponse(body, status_code=status_code, headers=never_kept | (headers or {}))
