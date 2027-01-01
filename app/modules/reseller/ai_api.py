"""`/api/v1/ai`: models, a team's keys, and what it spends. What a project shows of them is in
``ai_project_api.py``."""

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import paginate, project_of
from app.api.deps import get_current_api_admin, require_plugin, require_team_manager
from app.db import DB_SESSION
from app.models import AdminUser, TenantResource
from app.modules.reseller.ai_service import AiResellerService, money
from app.modules.reseller.schemas import (
    AiChatRequest,
    AiChatResponse,
    AiChatUsage,
    AiKeyCreated,
    AiKeyProvisionRequest,
    AiKeySummary,
    AiKeyUpdateRequest,
    AiModelSummary,
    AiStatusResponse,
    AiUsageEventSummary,
    AiUsageReport,
)
from app.services.audit import record
from app.services.project_links import place_of, project_slugs

router = APIRouter(prefix="/api/v1", tags=["api"])

_ON = [Depends(require_plugin("ai"))]
# Making, changing or buying: owners and admins only, as in the console.
_WRITE = [*_ON, Depends(require_team_manager)]


def _ai_model_summary(model: dict) -> AiModelSummary:
    pricing = model.get("pricing") if isinstance(model.get("pricing"), dict) else {}
    return AiModelSummary(
        id=str(model.get("id") or ""),
        name=str(model.get("name") or ""),
        context_length=int(model.get("context_length") or 0),
        prompt_price=str((pricing or {}).get("prompt") or ""),
        completion_price=str((pricing or {}).get("completion") or ""),
    )


def _ai_key_summary(data: dict, projects: dict[str, str] | None = None) -> AiKeySummary:
    return AiKeySummary(
        project=(projects or {}).get(data.get("project_id") or "", ""),
        hash=str(data.get("hash") or ""),
        label=str(data.get("label") or ""),
        name=str(data.get("name") or ""),
        limit=data.get("limit"),
        usage=float(data.get("usage") or 0),
        usage_monthly=(
            float(data["usage_monthly"]) if data.get("usage_monthly") is not None else None
        ),
        unknown=bool(data.get("unknown")),
        disabled=bool(data.get("disabled")),
    )


def _label(key: TenantResource | None, key_hash: str) -> str:
    return (key.display_name if key else "") or key_hash


def _limited(label: str, limit: float | None, reset: str) -> str:
    if limit is None:
        return f"{label}, no limit"
    return f"{label}, {money(limit)}" + (" a month" if reset == "monthly" else "")


async def _record(
    session: AsyncSession, admin: AdminUser, action: str, key: TenantResource | None, details: str
) -> None:
    account = key.tenant_id if key else admin.tenant_id or ""
    place = await place_of(session, account, key.project_id if key else None)
    record(session, admin, action, place, details, account=account)


@router.get("/ai/models", response_model=list[AiModelSummary], dependencies=_ON)
async def api_ai_models(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    _: AdminUser = Depends(get_current_api_admin),
) -> list[AiModelSummary]:
    """The resellable OpenRouter model catalog."""
    models = await AiResellerService(request).list_models()
    return paginate(response, [_ai_model_summary(m) for m in models], limit, offset)


@router.get("/ai/keys", response_model=list[AiKeySummary], dependencies=_ON)
async def api_ai_keys(
    request: Request,
    response: Response,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> list[AiKeySummary]:
    keys = await AiResellerService(request).list_keys_for_tenant(session, current_admin.tenant_id)
    projects = await project_slugs(session, current_admin.tenant_id or "")
    return paginate(response, [_ai_key_summary(k, projects) for k in keys], limit, offset)


@router.post("/ai/keys", response_model=AiKeyCreated, dependencies=_WRITE)
async def api_ai_provision_key(
    payload: AiKeyProvisionRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AiKeyCreated:
    """Provision a per-tenant OpenRouter runtime key (secret returned once)."""
    service = AiResellerService(request)
    project_id = await project_of(session, current_admin, payload.project)
    out = await service.provision_key_for_tenant(
        session, current_admin.tenant_id,
        label=payload.label, limit=payload.limit, limit_reset=payload.limit_reset,
        project_id=project_id,
    )
    label = str(out.get("label") or "")
    place = await place_of(session, current_admin.tenant_id or "", project_id)
    record(session, current_admin, "ai.create", place, _limited(label, payload.limit, payload.limit_reset))
    return AiKeyCreated(
        key=str(out.get("key") or ""), hash=str(out.get("hash") or ""),
        label=label, limit=out.get("limit"), address=str(out.get("address") or ""),
    )


@router.patch("/ai/keys/{key_hash}", response_model=AiKeySummary, dependencies=_WRITE)
async def api_ai_update_key(
    key_hash: str,
    payload: AiKeyUpdateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AiKeySummary:
    service = AiResellerService(request)
    data = await service.update_key_for_tenant(
        session, current_admin.tenant_id, key_hash,
        limit=payload.limit, disabled=payload.disabled,
    )
    key = await service.key_of_tenant(session, current_admin.tenant_id, key_hash)
    label = _label(key, key_hash)
    if payload.limit is not None:
        reset = str(data.get("limit_reset") or "")
        await _record(session, current_admin, "ai.limit", key, _limited(label, payload.limit, reset))
    if payload.disabled is not None:
        await _record(session, current_admin, "ai.pause" if payload.disabled else "ai.resume", key, label)
    return _ai_key_summary(data)


@router.delete("/ai/keys/{key_hash}", dependencies=_WRITE)
async def api_ai_revoke_key(
    key_hash: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> dict[str, bool]:
    service = AiResellerService(request)
    key = await service.revoke_key_for_tenant(session, current_admin.tenant_id, key_hash)
    await _record(session, current_admin, "ai.revoke", key, _label(key, key_hash))
    return {"ok": True}


@router.get("/ai/status", response_model=AiStatusResponse, dependencies=_ON)
async def api_ai_status(
    request: Request,
    _: AdminUser = Depends(get_current_api_admin),
) -> AiStatusResponse:
    """Which AI billing mode is live + the shared gateway key's remaining balance."""
    service = AiResellerService(request)
    credits = await service.platform_credits()
    total = float(credits.get("total_credits", 0) or 0)
    used = float(credits.get("total_usage", 0) or 0)
    return AiStatusResponse(
        mode=service.mode(),
        configured=service.mode() != "disabled",
        platform_credit_usd=max(0.0, total - used),
        platform_used_usd=used,
    )


@router.post("/ai/chat", response_model=AiChatResponse)
async def api_ai_chat(
    payload: AiChatRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AiChatResponse:
    """Gateway chat completion, metered into the tenant's prepaid credit wallet."""
    service = AiResellerService(request)
    body = payload.model_dump(exclude_none=True)
    out = await service.chat_for_tenant(session, current_admin.tenant_id, body=body)
    return AiChatResponse(
        completion=out.get("completion", {}),
        usage=AiChatUsage(**out.get("usage", {})),
        balance_usd=float(out.get("balance_usd", 0.0)),
    )


@router.get("/ai/usage", response_model=AiUsageReport, dependencies=_ON)
async def api_ai_usage(
    request: Request,
    days: int = 30,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> AiUsageReport:
    """Per-tenant AI spend: totals, per-model breakdown, and recent metered calls."""
    data = await AiResellerService(request).usage_for_tenant(
        session, current_admin.tenant_id, days=max(1, min(days, 365))
    )
    return AiUsageReport(
        total_billed_usd=data["total_billed_usd"],
        total_cost_usd=data["total_cost_usd"],
        total_requests=data["total_requests"],
        by_model=data["by_model"],
        events=[AiUsageEventSummary(**e) for e in data["events"]],
    )
