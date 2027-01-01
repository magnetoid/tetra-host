"""What a key spends, and holding back what the requests under way can cost.

The most that a request can cost is held before it is sent, in one UPDATE with the limit as its condition, so that two at
the same moment can't pass it together. Afterwards the true cost is charged and the rest let go."""

from datetime import UTC, datetime
from decimal import ROUND_CEILING, Decimal
from uuid import uuid4

from sqlalchemy import case, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import AiKey, AiUsageEvent
from app.models.billing import MICRO_USD_PER_USD
from app.times import utc_now

# What a process held is let go when it ends, and the next one sees that by this. The panel is one process.
PROCESS = uuid4().hex


def this_month() -> str:
    return datetime.now(UTC).strftime("%Y-%m")


def micro(dollars: Decimal) -> int:
    """Rounded up, so that many small ones aren't free."""
    return int((dollars * MICRO_USD_PER_USD).to_integral_value(ROUND_CEILING))


def used_now(key: AiKey) -> int:
    return key.used_micro_usd if key.month == this_month() else 0


def _used():
    return case((AiKey.month == this_month(), AiKey.used_micro_usd), else_=0)


def _held():
    return case((AiKey.held_by == PROCESS, AiKey.held_micro_usd), else_=0)


async def left(session: AsyncSession, key_id: str) -> int:
    """What may still be held."""
    found = await session.scalar(select(AiKey.limit_micro_usd - _used() - _held()).where(AiKey.id == key_id))
    return max(0, int(found or 0))


async def hold_in(session: AsyncSession, key_id: str, amount: int) -> bool:
    """Whether the limit had room for it."""
    done = await session.execute(
        update(AiKey)
        .where(AiKey.id == key_id, AiKey.disabled.is_(False), _used() + _held() + amount <= AiKey.limit_micro_usd)
        .values(
            used_micro_usd=_used(), month=this_month(), held_micro_usd=_held() + amount, held_by=PROCESS,
            last_used_at=utc_now(),
        )
        .execution_options(synchronize_session=False)
    )
    return done.rowcount == 1


async def settle(key_id: str | None, held: int, event: AiUsageEvent | None) -> None:
    """Lets go what was held, and charges ``event`` if it came to one."""
    async with session_scope() as session:
        if key_id is not None:
            rest = _held() - held
            await session.execute(
                update(AiKey)
                .where(AiKey.id == key_id)
                .values(
                    used_micro_usd=_used() + (event.cost_micro_usd if event else 0), month=this_month(),
                    held_micro_usd=case((rest > 0, rest), else_=0), held_by=PROCESS,
                )
                .execution_options(synchronize_session=False)
            )
        if event is not None:
            session.add(event)

