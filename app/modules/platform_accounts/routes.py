"""`/api/v1/admin/accounts`, for platform admins only."""

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_platform_admin
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.platform_accounts.schemas import (
    AccountDetail,
    AccountMade,
    AccountPerson,
    AccountRow,
    NewAccount,
    NewOwner,
    OwnerLink,
    RoleIn,
)
from app.modules.platform_accounts.service import AccountError, AccountsService
from app.modules.team.service import TeamError

router = APIRouter(prefix="/api/v1/admin/accounts", tags=["api"])


def accounts(
    request: Request,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(require_platform_admin),
) -> AccountsService:
    return AccountsService(session, request, admin)


@contextmanager
def said_plainly() -> Iterator[None]:
    try:
        yield
    except (AccountError, TeamError) as exc:
        raise HTTPException(exc.status_code, exc.message) from exc


@router.get("", response_model=list[AccountRow])
async def list_accounts(
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    service: AccountsService = Depends(accounts),
) -> list[AccountRow]:
    return await service.list(limit=limit, offset=offset)


@router.post("", response_model=AccountMade, status_code=201)
async def create_account(body: NewAccount, service: AccountsService = Depends(accounts)) -> AccountMade:
    with said_plainly():
        return await service.create(body.name, body.owner_email, body.plan_key)


@router.get("/{slug}", response_model=AccountDetail)
async def show_account(slug: str, service: AccountsService = Depends(accounts)) -> AccountDetail:
    with said_plainly():
        return await service.one(slug)


@router.post("/{slug}/owner-link", response_model=OwnerLink, status_code=201)
async def make_owner_link(
    slug: str, body: NewOwner, service: AccountsService = Depends(accounts)
) -> OwnerLink:
    with said_plainly():
        return await service.invite_owner(slug, body.email)


@router.delete("/{slug}/invites/{invite_id}")
async def cancel_invite(
    slug: str, invite_id: str, service: AccountsService = Depends(accounts)
) -> dict[str, bool]:
    with said_plainly():
        await service.cancel_invite(slug, invite_id)
    return {"ok": True}


@router.post("/{slug}/people/{person_id}/role", response_model=AccountPerson)
async def change_role(
    slug: str, person_id: str, body: RoleIn, service: AccountsService = Depends(accounts)
) -> AccountPerson:
    with said_plainly():
        return await service.change_role(slug, person_id, body.role)
