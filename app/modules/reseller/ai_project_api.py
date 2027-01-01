"""`/api/v1/console/projects/{slug}/ai-access`: a project's AI keys with a monthly spending limit.

The panel makes them itself and counts what they spend (``app/modules/ai/keys.py``). Older ones are OpenRouter's, which
then is asked about their use on every listing. A new key is answered once and kept nowhere.
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_plugin
from app.db import DB_SESSION
from app.models.tenant_resource import PROVIDER_PANEL, RESOURCE_TYPE_AI_KEY, TenantResource
from app.modules.ai import keys as panel_keys
from app.modules.ai.source import source_key
from app.modules.console.api import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.modules.reseller.ai_service import AiResellerService, money
from app.modules.workspaces.service import WorkspaceService
from app.services.audit import record
from app.services.http import ProviderAPIError
from app.services.openrouter import MODE_KEYS, OPENROUTER_API

router = APIRouter(
    prefix="/api/v1/console/projects", tags=["api"], dependencies=[Depends(require_plugin("ai"))]
)

NOT_SET_UP = "AI access isn't set up on this platform yet."
NO_NAME = "Give the key a name."
NO_LIMIT = "Set a monthly limit above $0."


class KeyOut(Out):
    """``used`` is this month's spending in dollars. ``known`` is False when OpenRouter didn't
    answer, and then the limit and use are unknown."""

    hash: str
    label: str
    limit: float | None
    used: float
    disabled: bool
    known: bool


class AiAccessOut(Out):
    """``unlinked`` are the team's keys of no project. ``configured``: new ones can be made."""

    keys: list[KeyOut]
    unlinked: list[KeyOut]
    configured: bool


class KeyMade(Out):
    """The secret is shown this once. Apps send it to ``base_url``."""

    key: KeyOut
    secret: str
    base_url: str


class KeyIn(BaseModel):
    label: str
    limit: float


class KeyChange(BaseModel):
    limit: float | None = None
    disabled: bool | None = None


def _used(data: dict) -> float:
    """This month's spending: OpenRouter's ``usage_monthly``, or all of it when it has none."""
    monthly = data.get("usage_monthly")
    return float(monthly if monthly is not None else data.get("usage") or 0)


class AiAccess:
    def __init__(self, console: ConsoleService, session: AsyncSession) -> None:
        self.console = console
        self.session = session
        self.team = console.team
        self.service = AiResellerService(console.request)

    async def configured(self) -> bool:
        if await panel_keys.can_make(self.session, self.team):
            return True
        if await source_key(self.session) is not None:
            return False  # The panel makes the keys, but not for this account.
        return self.service.mode() == MODE_KEYS and bool(self.service.settings.enable_provider_actions)

    async def _views(self, rows: list[TenantResource]) -> list[KeyOut]:
        """Those of OpenRouter are asked about all at once, so a slow answer costs one wait."""
        ours = await panel_keys.told(self.session, [r.external_id for r in rows if r.provider == PROVIDER_PANEL])
        return list(await asyncio.gather(*(self._view(r, ours.get(r.external_id)) for r in rows)))

    async def _view(self, row: TenantResource, data: dict | None = None) -> KeyOut:
        if data is None and row.provider != PROVIDER_PANEL:
            try:
                data = await self.service.client.get_key(row.external_id)
            except ProviderAPIError:
                data = None
        if not data:
            return KeyOut(hash=row.external_id, label=row.display_name, limit=None, used=0.0,
                          disabled=False, known=False)
        limit = data.get("limit")
        return KeyOut(
            hash=row.external_id, label=row.display_name or str(data.get("label") or ""),
            limit=float(limit) if limit is not None else None, used=_used(data),
            disabled=bool(data.get("disabled")), known=True,
        )

    async def project_id(self, slug: str) -> str:
        return (await self.console.find_project(slug)).id

    async def _rows(self, project_id: str | None) -> list[TenantResource]:
        """The project's keys, or with None the team's keys of no project."""
        linked = (
            TenantResource.project_id.is_(None) if project_id is None
            else TenantResource.project_id == project_id
        )
        return list(
            await self.session.scalars(
                select(TenantResource)
                .where(
                    TenantResource.tenant_id == self.team,
                    TenantResource.resource_type == RESOURCE_TYPE_AI_KEY,
                    linked,
                )
                .order_by(TenantResource.created_at)
            )
        )

    async def _owned(self, key_hash: str) -> TenantResource:
        row = await self.session.scalar(
            select(TenantResource).where(
                TenantResource.tenant_id == self.team,
                TenantResource.resource_type == RESOURCE_TYPE_AI_KEY,
                TenantResource.external_id == key_hash,
            )
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Key not found.")
        return row

    async def _in(self, slug: str, key_hash: str) -> TenantResource:
        row = await self._owned(key_hash)
        if row.project_id != await self.project_id(slug):
            raise HTTPException(status_code=404, detail="Key not found.")
        return row

    def _record(self, action: str, slug: str, details: str) -> None:
        record(self.session, self.console.admin, action, f"{self.team}/{slug}", details)

    async def listing(self, slug: str) -> AiAccessOut:
        project_id = await self.project_id(slug)
        return AiAccessOut(
            keys=await self._views(await self._rows(project_id)),
            unlinked=await self._views(await self._rows(None)),
            configured=await self.configured(),
        )

    async def add(self, slug: str, payload: KeyIn) -> KeyMade:
        project_id = await self.project_id(slug)
        WorkspaceService.ensure_can_write(self.console.admin)
        label = " ".join(payload.label.split())[:80]
        if not label:
            raise HTTPException(status_code=422, detail=NO_NAME)
        if payload.limit <= 0:
            raise HTTPException(status_code=422, detail=NO_LIMIT)
        if not await self.configured():
            raise HTTPException(status_code=503, detail=NOT_SET_UP)
        out = await self.service.provision_key_for_tenant(
            self.session, self.team, label=label, limit=payload.limit, limit_reset="monthly",
            project_id=project_id,
        )
        if not out["hash"] or not out["key"]:
            raise HTTPException(status_code=502, detail="The key couldn't be made. Try again.")
        row = await self._owned(out["hash"])
        self._record("ai.create", slug, f"{label}, {money(payload.limit)} a month")
        key = KeyOut(hash=row.external_id, label=label, limit=payload.limit, used=0.0,
                     disabled=False, known=True)
        return KeyMade(key=key, secret=out["key"], base_url=out.get("address") or OPENROUTER_API)

    async def change(self, slug: str, key_hash: str, payload: KeyChange) -> KeyOut:
        row = await self._in(slug, key_hash)
        WorkspaceService.ensure_can_write(self.console.admin)
        if payload.limit is not None:
            if payload.limit <= 0:
                raise HTTPException(status_code=422, detail=NO_LIMIT)
            used = (await self._views([row]))[0].used
            if payload.limit < used:
                raise HTTPException(
                    status_code=422,
                    detail=f"This key has used ${used:.2f} this month, so the limit can't be lower.",
                )
        data = await self.service.update_key_for_tenant(
            self.session, self.team, key_hash, limit=payload.limit, disabled=payload.disabled
        )
        if payload.limit is not None:
            self._record("ai.limit", slug, f"{row.display_name}, {money(payload.limit)} a month")
        if payload.disabled is not None:
            self._record("ai.pause" if payload.disabled else "ai.resume", slug, row.display_name)
        return await self._view(row, data or None)

    async def move(self, slug: str, key_hash: str) -> KeyOut:
        row = await self._owned(key_hash)
        project_id = await self.project_id(slug)
        WorkspaceService.ensure_can_write(self.console.admin)
        if row.project_id is not None and row.project_id != project_id:
            raise HTTPException(status_code=409, detail="This key belongs to another project.")
        row.project_id = project_id
        await self.session.flush()
        self._record("ai.move", slug, row.display_name)
        return (await self._views([row]))[0]

    async def remove(self, slug: str, key_hash: str) -> None:
        row = await self._in(slug, key_hash)
        WorkspaceService.ensure_can_write(self.console.admin)
        label = row.display_name
        await self.service.revoke_key_for_tenant(self.session, self.team, key_hash)
        self._record("ai.revoke", slug, label)


def get_ai_access(
    console: ConsoleService = Depends(get_console, scope="function"), session: AsyncSession = DB_SESSION
) -> AiAccess:
    return AiAccess(console, session)


_Ai = Depends(get_ai_access)


@router.get("/{slug}/ai-access", response_model=AiAccessOut)
async def api_console_ai_access(slug: str, ai: AiAccess = _Ai) -> AiAccessOut:
    return await ai.listing(slug)


@router.post("/{slug}/ai-access", response_model=KeyMade, status_code=201)
async def api_console_add_ai_key(slug: str, payload: KeyIn, ai: AiAccess = _Ai) -> KeyMade:
    return await ai.add(slug, payload)


@router.patch("/{slug}/ai-access/{key_hash}", response_model=KeyOut)
async def api_console_change_ai_key(
    slug: str, key_hash: str, payload: KeyChange, ai: AiAccess = _Ai
) -> KeyOut:
    return await ai.change(slug, key_hash, payload)


@router.post("/{slug}/ai-access/{key_hash}/move", response_model=KeyOut)
async def api_console_move_ai_key(slug: str, key_hash: str, ai: AiAccess = _Ai) -> KeyOut:
    """A key of no project comes into this one."""
    return await ai.move(slug, key_hash)


@router.delete("/{slug}/ai-access/{key_hash}", status_code=204, response_class=Response)
async def api_console_revoke_ai_key(slug: str, key_hash: str, ai: AiAccess = _Ai) -> Response:
    """Apps using the key stop getting answers."""
    await ai.remove(slug, key_hash)
    return Response(status_code=204)
