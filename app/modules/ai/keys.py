"""The panel's own AI keys. Each has a ``TenantResource`` with its name and project, like every other AI key.

What is told about one has the form of the source's answers, which the older keys are read from."""

import hashlib
import secrets
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AiKey
from app.models.billing import MICRO_USD_PER_USD
from app.modules.ai.accounts import may_use
from app.modules.ai.charging import used_now
from app.modules.ai.source import source_key
from app.services.refusals import Refused

PREFIX = "tai_"
MOST_DOLLARS = 100_000


class KeyLimitRefused(Refused):
    status_code = 422


def base_address() -> str:
    """Where apps send their questions."""
    return f"{get_settings().base_url.rstrip('/')}/ai/v1"


def hash_of(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


async def can_make(session: AsyncSession, tenant_id: str | None) -> bool:
    """Whether the panel makes the account's keys itself."""
    if not get_settings().enable_provider_actions:
        return False
    key = await source_key(session)
    return key is not None and bool(key.value) and await may_use(session, tenant_id)


def _micro(limit: float | None) -> int:
    if limit is None or not 0 < limit <= MOST_DOLLARS or round(limit * MICRO_USD_PER_USD) < 1:
        raise KeyLimitRefused(f"Set a monthly limit above $0 and up to ${MOST_DOLLARS:,}.")
    return round(limit * MICRO_USD_PER_USD)


def _told(key: AiKey) -> dict[str, Any]:
    used = used_now(key) / MICRO_USD_PER_USD
    return {
        "hash": key.id, "limit": key.limit_micro_usd / MICRO_USD_PER_USD, "limit_reset": "monthly",
        "usage": used, "usage_monthly": used, "disabled": key.disabled,
    }


async def make(session: AsyncSession, tenant_id: str, limit: float | None) -> tuple[str, dict[str, Any]]:
    """The key itself, which is kept nowhere, and what is told about it."""
    secret = PREFIX + secrets.token_urlsafe(32)
    key = AiKey(tenant_id=tenant_id, secret_hash=hash_of(secret), ends_in=secret[-4:], limit_micro_usd=_micro(limit))
    session.add(key)
    await session.flush()
    return secret, _told(key)


async def told(session: AsyncSession, ids: list[str]) -> dict[str, dict[str, Any]]:
    """By id. One that is gone isn't among them."""
    if not ids:
        return {}
    # Read anew: requests are charged while somebody looks.
    rows = await session.scalars(select(AiKey).where(AiKey.id.in_(ids)).execution_options(populate_existing=True))
    return {key.id: _told(key) for key in rows}


async def change(
    session: AsyncSession, key_id: str, *, limit: float | None = None, disabled: bool | None = None
) -> dict[str, Any]:
    key = await session.get(AiKey, key_id, populate_existing=True)
    if key is None:
        raise KeyLimitRefused("Key not found.", 404)
    if limit is not None:
        key.limit_micro_usd = _micro(limit)
    if disabled is not None:
        key.disabled = disabled
    await session.flush()
    return _told(key)


async def remove(session: AsyncSession, key_id: str) -> None:
    key = await session.get(AiKey, key_id)
    if key is not None:
        await session.delete(key)
        await session.flush()
