"""A new account that somebody makes for themself, from the open sign-up page."""

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import AdminUser, Tenant
from app.models.tenant import TENANT_PENDING
from app.modules.auth.schemas import SignupRequest
from app.modules.auth.service import AuthService
from app.rate_limit import InMemoryRateLimiter
from app.services.account_mail import new_account_waits
from app.services.audit import record
from app.services.refusals import Refused

_FULL = "Signup is temporarily unavailable. Please try again later."


async def sign_up(
    session: AsyncSession, settings: Settings, limiter: InMemoryRateLimiter, wanted: SignupRequest, address: str
) -> AdminUser | None:
    """The owner of a new account, which waits for a platform admin. None when the email already
    has one: the answer mustn't tell that. ``address`` is the computer that asks; one alone can't
    fill the list of those that wait."""
    decision = await limiter.check(
        f"signup:{address}", limit=settings.signup_rate_per_hour, window_seconds=3600
    )
    if not decision.allowed:
        raise Refused(f"Too many signup attempts. Try again in {decision.retry_after_seconds}s.", 429)
    if await _waiting(session) >= settings.max_pending_tenants:
        raise Refused(_FULL, 429)
    if await _waiting(session, Tenant.signup_ip == address) >= settings.max_pending_tenants_per_ip:
        raise Refused(_FULL, 429)
    try:
        owner = await AuthService(session).signup(
            email=wanted.email, password=wanted.password, org_name=wanted.org_name, signup_ip=address
        )
    except ValueError as exc:
        raise Refused(str(exc), 422) from exc
    if owner is not None and (account := await session.get(Tenant, owner.tenant_id)):
        record(session, owner, "account.create", account.slug, account.name)
        await new_account_waits(session, account, owner)
    return owner


async def _waiting(session: AsyncSession, *which: ColumnElement[bool]) -> int:
    return await session.scalar(
        select(func.count()).select_from(Tenant).where(Tenant.status == TENANT_PENDING, *which)
    ) or 0
