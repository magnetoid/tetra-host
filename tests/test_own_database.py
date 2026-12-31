"""Every test has a database of its own, whichever kind the suite runs on."""

import asyncio

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.db import get_engine, session_scope
from app.models import Tenant


@pytest.mark.parametrize("_turn", [1, 2])
def test_every_test_starts_with_a_database_of_its_own(_turn):
    async def work() -> int:
        async with session_scope() as session:
            session.add(Tenant(name="Only here", slug="only-here"))
            await session.flush()
            return await session.scalar(
                select(func.count()).select_from(Tenant).where(Tenant.name == "Only here")
            )

    assert asyncio.run(work()) == 1


@pytest.mark.needs_postgres
def test_the_number_of_connections_is_a_setting(monkeypatch):
    monkeypatch.setattr(get_settings(), "database_pool_size", 4)
    pool = get_engine().sync_engine.pool
    assert (pool.size(), pool._max_overflow) == (4, 8)
