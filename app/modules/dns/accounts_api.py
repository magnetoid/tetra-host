"""`/api/v1/admin/cloudflare/accounts`, for platform admins only."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_platform_admin
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.dns.accounts import CloudflareAccountsService
from app.modules.dns.schemas import CloudflareAccounts, CloudflareAccountSwitch

router = APIRouter(prefix="/api/v1/admin/cloudflare", tags=["api"])


def accounts(
    request: Request, session: AsyncSession = DB_SESSION, admin: AdminUser = Depends(require_platform_admin)
) -> CloudflareAccountsService:
    return CloudflareAccountsService(request, session, admin)


@router.get("/accounts", response_model=CloudflareAccounts)
async def cloudflare_accounts(service: CloudflareAccountsService = Depends(accounts)) -> CloudflareAccounts:
    return await service.show()


@router.put("/accounts/{account_id}", response_model=CloudflareAccounts)
async def switch_cloudflare_account(
    account_id: str, body: CloudflareAccountSwitch, service: CloudflareAccountsService = Depends(accounts)
) -> CloudflareAccounts:
    return await service.switch(account_id, on=body.on)
