"""Which accounts may use the models. Nobody else's until the source agrees that access is sold on."""

from sqlalchemy import delete, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AiAccount, Tenant
from app.services.refusals import Refused
from app.times import utc_now


class NoSuchAccount(Refused):
    status_code = 404


async def may_use(session: AsyncSession, tenant_id: str | None) -> bool:
    if not tenant_id:
        return False
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None or not tenant.is_active:
        return False
    return tenant.is_platform_scope or await session.get(AiAccount, tenant_id) is not None


async def accounts(session: AsyncSession) -> list[tuple[Tenant, bool]]:
    """Everybody by name, with whether they may."""
    let_in = set(await session.scalars(select(AiAccount.tenant_id)))
    rows = await session.scalars(select(Tenant).order_by(Tenant.name, Tenant.id))
    return [(t, t.is_platform_scope or t.id in let_in) for t in rows]


async def let_in(session: AsyncSession, slug: str, *, on: bool) -> tuple[Tenant, bool]:
    """The account, and whether that is a change."""
    tenant = await session.scalar(select(Tenant).where(Tenant.slug == slug))
    if tenant is None:
        raise NoSuchAccount("There is no account like that.")
    if tenant.is_platform_scope:
        if not on:
            raise Refused("The platform's own account always may.", 409)
        return tenant, False
    if on:
        dialect = sqlite if session.get_bind().dialect.name == "sqlite" else postgresql
        done = await session.execute(
            dialect.insert(AiAccount).values(tenant_id=tenant.id, created_at=utc_now())
            .on_conflict_do_nothing(index_elements=["tenant_id"])
        )
    else:
        done = await session.execute(delete(AiAccount).where(AiAccount.tenant_id == tenant.id))
    return tenant, done.rowcount > 0
