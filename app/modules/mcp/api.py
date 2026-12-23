"""`/api/v1/console/ai-apps`: the signed-in person's own AI apps."""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, require_plugin
from app.config import get_settings
from app.db import DB_SESSION
from app.models import AdminUser, ApiToken
from app.modules.console.view import Out, aware
from app.modules.mcp.service import AiAppError, AiAppService
from app.services.api_tokens import has_expired

router = APIRouter(
    prefix="/api/v1/console/ai-apps", tags=["api"], dependencies=[Depends(require_plugin("mcp"))]
)


class AiAppOut(Out):
    id: str
    name: str
    # Whether it may change things. If not, it isn't even told about the tools that do.
    changes: bool
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    expired: bool


class AiAppsOut(Out):
    address: str
    keys: list[AiAppOut]


class AiAppMadeOut(AiAppOut):
    """``secret`` is the key itself, answered only this once."""

    address: str
    secret: str


class AiAppIn(Out):
    name: str
    changes: bool = False
    days: Literal[30, 90, 365]


async def get_ai_apps(
    session: AsyncSession = DB_SESSION, admin: AdminUser = Depends(get_current_api_admin)
) -> AsyncIterator[AiAppService]:
    try:
        yield AiAppService(session, admin)
    except AiAppError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


AiApps = Depends(get_ai_apps, scope="function")


def _address() -> str:
    return f"{get_settings().base_url.rstrip('/')}/mcp"


def _facts(key: ApiToken) -> dict:
    return {
        "id": key.id, "name": key.name, "changes": key.scope == "full", "prefix": key.prefix,
        "created_at": aware(key.created_at),
        "last_used_at": aware(key.last_used_at) if key.last_used_at else None,
        "expires_at": aware(key.expires_at) if key.expires_at else None,
        "expired": has_expired(key),
    }


@router.get("", response_model=AiAppsOut)
async def api_ai_apps(ai_apps: AiAppService = AiApps) -> AiAppsOut:
    keys = await ai_apps.connected()
    return AiAppsOut(address=_address(), keys=[AiAppOut(**_facts(key)) for key in keys])


@router.post("", response_model=AiAppMadeOut, status_code=status.HTTP_201_CREATED)
async def api_connect_ai_app(payload: AiAppIn, ai_apps: AiAppService = AiApps) -> AiAppMadeOut:
    """Make a key for one AI app. It works only at the address of AI apps, not for the API."""
    made = await ai_apps.connect(payload.name, changes=payload.changes, days=payload.days)
    return AiAppMadeOut(**_facts(made.row), address=_address(), secret=made.secret)


@router.delete("/{key_id}")
async def api_disconnect_ai_app(key_id: str, ai_apps: AiAppService = AiApps) -> dict[str, bool]:
    await ai_apps.disconnect(key_id)
    return {"ok": True}
