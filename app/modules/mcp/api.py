"""`/api/v1/console/ai-apps`: the signed-in person's own AI apps."""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, require_plugin, require_sign_in
from app.db import DB_SESSION
from app.models import AdminUser, ApiToken
from app.modules.console.view import Out
from app.modules.mcp.asking import Asking, May
from app.modules.mcp.clients import NotVerified
from app.modules.mcp.oauth import only_with_sign_in, resource, sign_in_works
from app.modules.mcp.service import AiAppError, AiAppService
from app.services.api_tokens import has_expired
from app.times import aware

router = APIRouter(
    prefix="/api/v1/console/ai-apps", tags=["api"], dependencies=[Depends(require_plugin("mcp"))]
)


class AiAppOut(Out):
    id: str
    name: str
    # Whether it may change things. If not, it isn't even told about the tools that do.
    changes: bool
    prefix: str
    # Whose app it is, for one that connected by signing in. None for a key made by hand.
    host: str | None
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    expired: bool


class AiAppsOut(Out):
    address: str
    # Whether AI apps can connect by signing in, too.
    sign_in: bool
    keys: list[AiAppOut]


class AiAppMadeOut(AiAppOut):
    """``secret`` is the key itself, answered only this once."""

    address: str
    secret: str


class AiAppIn(Out):
    name: str
    changes: bool = False
    days: Literal[30, 90, 365]


class AskedPersonOut(Out):
    id: str
    email: str
    team: str


class AiAppRequestOut(Out):
    app: str
    host: str
    # Where the answer goes, when that isn't the app's own website.
    goes_to: str | None
    # It goes to a program on the person's own computer.
    local: bool
    person: AskedPersonOut
    name: str
    may: list[May]
    # Where "no" leads.
    cancel: str
    problem: str | None


class AiAppApprovalIn(Out):
    query: str
    person_id: str
    name: str
    may: May


class AiAppApprovedOut(Out):
    address: str


async def get_ai_apps(
    session: AsyncSession = DB_SESSION, admin: AdminUser = Depends(get_current_api_admin)
) -> AsyncIterator[AiAppService]:
    try:
        yield AiAppService(session, admin)
    except AiAppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


AiApps = Depends(get_ai_apps, scope="function")


async def get_asking(
    request: Request, session: AsyncSession = DB_SESSION, person: AdminUser = Depends(require_sign_in)
) -> AsyncIterator[Asking]:
    try:
        yield Asking(session, person, request.app.state.rate_limiter)
    except NotVerified as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
    except AiAppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


ToAsk = Depends(get_asking, scope="function")


def _facts(key: ApiToken) -> dict:
    return {
        "id": key.id, "name": key.name, "changes": key.scope == "full", "prefix": key.prefix,
        "host": urlsplit(key.client_id).hostname if key.client_id else None,
        "created_at": aware(key.created_at),
        "last_used_at": aware(key.last_used_at) if key.last_used_at else None,
        "expires_at": aware(key.expires_at) if key.expires_at else None,
        "expired": has_expired(key),
    }


@router.get("", response_model=AiAppsOut)
async def api_ai_apps(ai_apps: AiAppService = AiApps) -> AiAppsOut:
    keys = await ai_apps.connected()
    return AiAppsOut(
        address=resource(), sign_in=sign_in_works(), keys=[AiAppOut(**_facts(key)) for key in keys]
    )


@router.post("", response_model=AiAppMadeOut, status_code=status.HTTP_201_CREATED)
async def api_connect_ai_app(payload: AiAppIn, ai_apps: AiAppService = AiApps) -> AiAppMadeOut:
    """Make a key for one AI app. It works only at the address of AI apps, not for the API."""
    made = await ai_apps.connect(payload.name, changes=payload.changes, days=payload.days)
    return AiAppMadeOut(**_facts(made.row), address=resource(), secret=made.secret)


@router.get("/request", response_model=AiAppRequestOut, dependencies=[Depends(only_with_sign_in)])
async def api_ai_app_request(
    request: Request, asking: Asking = ToAsk, person: AdminUser = Depends(require_sign_in)
) -> AiAppRequestOut:
    """What a person has to know before an AI app connects. Takes OAuth's parameters as the app sent
    them."""
    asked = await asking.read(request.url.query)
    return AiAppRequestOut(
        app=asked.client.name, host=asked.client.host, goes_to=asked.goes_to, local=asked.local,
        person=AskedPersonOut(
            id=person.id, email=person.email, team=person.tenant.name if person.tenant else ""
        ),
        name=await asking.free_name(asked), may=await asking.choices(), cancel=asked.cancel,
        problem=asked.problem,
    )


@router.post("/approve", response_model=AiAppApprovedOut, dependencies=[Depends(only_with_sign_in)])
async def api_approve_ai_app(payload: AiAppApprovalIn, asking: Asking = ToAsk) -> AiAppApprovedOut:
    """The person said yes. Answers where to send them next."""
    return AiAppApprovedOut(address=await asking.approve(
        payload.query, person_id=payload.person_id, name=payload.name, may=payload.may
    ))


@router.delete("/{key_id}")
async def api_disconnect_ai_app(key_id: str, ai_apps: AiAppService = AiApps) -> dict[str, bool]:
    await ai_apps.disconnect(key_id)
    return {"ok": True}
