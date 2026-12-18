"""`/api/v1`: what the console's Mail tab needs besides the endpoints in ``api/routes.py``."""

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, require_plugin
from app.db import get_db_session
from app.models import AdminUser
from app.modules.mail.service import MailService
from app.services.http import ProviderAPIError

SILENT = "Mail can't be reached right now."

router = APIRouter(prefix="/api/v1", tags=["api"], dependencies=[Depends(require_plugin("mail"))])


class MailSetup(BaseModel):
    """Whether mail can be set up on a domain, and if not, why. Never who has it."""

    allowed: bool
    reason: str = ""


class MailUsageOut(BaseModel):
    """A team's mail against its plan. Storage counts what is given to each mailbox."""

    mailboxes_used: int
    mailboxes_limit: int
    storage_mb_used: int
    storage_mb_limit: int
    unlimited: bool = False


@router.get("/mail/usage", response_model=MailUsageOut)
async def api_mail_usage(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    admin: AdminUser = Depends(get_current_api_admin),
) -> MailUsageOut:
    try:
        usage = await MailService(request).usage_for_tenant(session, admin.tenant_id)
    except ProviderAPIError as exc:
        raise HTTPException(status_code=503, detail=SILENT) from exc
    return MailUsageOut(**asdict(usage))


@router.get("/mail/domains/{domain}/setup", response_model=MailSetup)
async def api_mail_setup(
    domain: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    admin: AdminUser = Depends(get_current_api_admin),
) -> MailSetup:
    try:
        reason = await MailService(request).setup_refusal(session, admin.tenant_id, domain)
    except ProviderAPIError as exc:
        raise HTTPException(status_code=503, detail=SILENT) from exc
    return MailSetup(allowed=not reason, reason=reason)
