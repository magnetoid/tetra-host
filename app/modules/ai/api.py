"""`/api/v1/console/llm-models` for everybody, and `/api/v1/admin/ai` for platform admins."""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_current_api_admin,
    require_platform_admin,
    require_plugin,
    require_team_manager,
)
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.ai.schemas import (
    AiAccountOut,
    AiAccountSwitch,
    LlmModels,
    ModelSwitch,
    SourceIn,
    SourceOut,
    Tried,
    Try,
)
from app.modules.ai.service import LlmModelsService

router = APIRouter(prefix="/api/v1", tags=["api"])

_ADMIN = [Depends(require_platform_admin), Depends(require_plugin("ai", level="platform"))]


def models(
    request: Request, session: AsyncSession = DB_SESSION, person: AdminUser = Depends(get_current_api_admin)
) -> LlmModelsService:
    return LlmModelsService(request, session, person)


@router.get("/console/llm-models", response_model=LlmModels, dependencies=[Depends(require_plugin("ai"))])
async def llm_models(service: LlmModelsService = Depends(models)) -> LlmModels:
    """Those that are on. A platform admin gets all there are."""
    return await service.show()


@router.post(
    "/console/llm-models/try", response_model=Tried,
    dependencies=[Depends(require_plugin("ai")), Depends(require_team_manager)],
)
async def try_llm_model(body: Try, service: LlmModelsService = Depends(models)) -> Tried:
    """One short question, counted as the account's use."""
    return await service.try_it(body.id, body.text)


@router.get("/admin/ai/accounts", response_model=list[AiAccountOut], dependencies=_ADMIN)
async def ai_accounts(service: LlmModelsService = Depends(models)) -> list[AiAccountOut]:
    return await service.accounts()


@router.put("/admin/ai/accounts", response_model=AiAccountOut, dependencies=_ADMIN)
async def let_ai_account_in(body: AiAccountSwitch, service: LlmModelsService = Depends(models)) -> AiAccountOut:
    return await service.let_in(body)


@router.put("/admin/ai/source", response_model=SourceOut, dependencies=_ADMIN)
async def set_ai_source(body: SourceIn, service: LlmModelsService = Depends(models)) -> SourceOut:
    return await service.set_key(body.key)


@router.delete("/admin/ai/source", status_code=204, dependencies=_ADMIN)
async def remove_ai_source(service: LlmModelsService = Depends(models)) -> Response:
    await service.remove_key()
    return Response(status_code=204)


@router.put("/admin/ai/models", response_model=ModelSwitch, dependencies=_ADMIN)
async def switch_ai_model(body: ModelSwitch, service: LlmModelsService = Depends(models)) -> ModelSwitch:
    return await service.switch(body)
