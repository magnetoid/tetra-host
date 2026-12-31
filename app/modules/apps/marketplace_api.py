"""`/api/v1/marketplace`: what can be installed, one entry for each app. Installing is `POST /apps/install`."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, require_plugin
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.apps.marketplace import page_of
from app.modules.apps.schemas import MarketplaceApp, MarketplaceEntry, MarketplaceList
from app.services.quota import QuotaService
from app.services.shelf import CATEGORIES, find, shelf

router = APIRouter(prefix="/api/v1/marketplace", tags=["api"], dependencies=[Depends(require_plugin("templates"))])


@router.get("", response_model=MarketplaceList)
async def api_marketplace(current_admin: AdminUser = Depends(get_current_api_admin)) -> MarketplaceList:
    # The first one reads every template.
    apps = await asyncio.to_thread(shelf)
    return MarketplaceList(
        categories=list(CATEGORIES), apps=[MarketplaceEntry(**app.model_dump(exclude={"kinds"})) for app in apps]
    )


@router.get("/{app_id}", response_model=MarketplaceApp)
async def api_marketplace_app(
    app_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> MarketplaceApp:
    app = await asyncio.to_thread(find, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="This app isn't in the marketplace.")
    allocation = await QuotaService(session, current_admin.tenant_id or "").plan_allocation()
    return await asyncio.to_thread(page_of, app, mem_mb=allocation.mem_mb)
