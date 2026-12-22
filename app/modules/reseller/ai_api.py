"""`/api/v1/console/projects/{slug}/ai-access`: a project's AI keys, OpenRouter runtime keys with a
monthly spending limit.

A new key is answered once and kept nowhere; only its hash is recorded. What a key has used and its
limit are OpenRouter's, read on every listing.
"""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_plugin
from app.db import DB_SESSION
from app.models.tenant_resource import PROVIDER_OPENROUTER, RESOURCE_TYPE_AI_KEY, TenantResource
from app.modules.console.routes import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.modules.reseller.ai_service import AiResellerService
from app.modules.reseller.service import ResellerError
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


def _money(amount: float) -> str:
    return f"${amount:.0f}" if amount == int(amount) else f"${amount:.2f}"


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

    @property
    def configured(self) -> bool:
        return self.service.mode() == MODE_KEYS and bool(self.service.settings.enable_provider_actions)

    def _provider_error(self, exc: Exception) -> HTTPException:
        if isinstance(exc, ResellerError):
            return HTTPException(status_code=exc.status_code, detail=exc.message)
        return HTTPException(status_code=getattr(exc, "status_code", None) or 502, detail=str(exc))

    async def _view(self, row: TenantResource, data: dict | None = None) -> KeyOut:
        if data is None:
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
                    TenantResource.provider == PROVIDER_OPENROUTER,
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
                TenantResource.provider == PROVIDER_OPENROUTER,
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
            # OpenRouter is asked about every key at once, so a slow answer costs one wait.
            keys=list(await asyncio.gather(*(self._view(r) for r in await self._rows(project_id)))),
            unlinked=list(await asyncio.gather(*(self._view(r) for r in await self._rows(None)))),
            configured=self.configured,
        )

    async def add(self, slug: str, payload: KeyIn) -> KeyMade:
        project_id = await self.project_id(slug)
        WorkspaceService.ensure_can_write(self.console.admin)
        label = " ".join(payload.label.split())[:80]
        if not label:
            raise HTTPException(status_code=422, detail=NO_NAME)
        if payload.limit <= 0:
            raise HTTPException(status_code=422, detail=NO_LIMIT)
        if not self.configured:
            raise HTTPException(status_code=503, detail=NOT_SET_UP)
        try:
            out = await self.service.provision_key_for_tenant(
                self.session, self.team, label=label, limit=payload.limit, limit_reset="monthly",
                project_id=project_id,
            )
        except (ResellerError, ProviderAPIError) as exc:
            raise self._provider_error(exc) from exc
        if not out["hash"] or not out["key"]:
            raise HTTPException(status_code=502, detail="OpenRouter made no key. Try again.")
        row = await self._owned(out["hash"])
        self._record("ai.create", slug, f"{label}, {_money(payload.limit)} a month")
        key = KeyOut(hash=row.external_id, label=label, limit=payload.limit, used=0.0,
                     disabled=False, known=True)
        return KeyMade(key=key, secret=out["key"], base_url=OPENROUTER_API)

    async def change(self, slug: str, key_hash: str, payload: KeyChange) -> KeyOut:
        row = await self._in(slug, key_hash)
        WorkspaceService.ensure_can_write(self.console.admin)
        if payload.limit is not None:
            if payload.limit <= 0:
                raise HTTPException(status_code=422, detail=NO_LIMIT)
            try:
                used = _used(await self.service.client.get_key(key_hash))
            except ProviderAPIError as exc:
                raise self._provider_error(exc) from exc
            if payload.limit < used:
                raise HTTPException(
                    status_code=422,
                    detail=f"This key has used ${used:.2f} this month, so the limit can't be lower.",
                )
        try:
            data = await self.service.update_key_for_tenant(
                self.session, self.team, key_hash, limit=payload.limit, disabled=payload.disabled
            )
        except (ResellerError, ProviderAPIError) as exc:
            raise self._provider_error(exc) from exc
        if payload.limit is not None:
            self._record("ai.limit", slug, f"{row.display_name}, {_money(payload.limit)} a month")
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
        return await self._view(row)

    async def remove(self, slug: str, key_hash: str) -> None:
        row = await self._in(slug, key_hash)
        WorkspaceService.ensure_can_write(self.console.admin)
        label = row.display_name
        try:
            await self.service.revoke_key_for_tenant(self.session, self.team, key_hash)
        except (ResellerError, ProviderAPIError) as exc:
            raise self._provider_error(exc) from exc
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
