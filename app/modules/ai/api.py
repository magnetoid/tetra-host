"""`/api/v1/console/llm-models` for everybody, and `/api/v1/admin/ai` for platform admins."""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, require_platform_admin, require_plugin
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.ai.schemas import LlmModels, ModelSwitch, SourceIn, SourceOut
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
