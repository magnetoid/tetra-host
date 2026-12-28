"""`/api/v1/admin/mail`, for platform admins only."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_platform_admin
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.panel_mail.schemas import MailMessages, MailSetupIn, PanelMailSetup, TestResult
from app.modules.panel_mail.service import PanelMailService

router = APIRouter(prefix="/api/v1/admin/mail", tags=["api"])


def mail(
    session: AsyncSession = DB_SESSION, admin: AdminUser = Depends(require_platform_admin)
) -> PanelMailService:
    return PanelMailService(session, admin)


@router.get("", response_model=PanelMailSetup)
async def show_setup(service: PanelMailService = Depends(mail)) -> PanelMailSetup:
    return await service.show()


@router.put("", response_model=PanelMailSetup)
async def save_setup(body: MailSetupIn, service: PanelMailService = Depends(mail)) -> PanelMailSetup:
    return await service.save(body)


@router.post("/test", response_model=TestResult)
async def send_test(service: PanelMailService = Depends(mail)) -> TestResult:
    return await service.test()


@router.get("/messages", response_model=MailMessages)
async def last_messages(service: PanelMailService = Depends(mail)) -> MailMessages:
    return MailMessages(messages=await service.messages())
