"""The panel runs on enterprise Linux 8, whose SQLite is 3.26. What came to SQLite later isn't used.

The whole suite also runs on such a system on GitHub. This finds the same thing on any computer.
"""

import asyncio
import re

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.db import session_scope
from app.modules.billing.credits import CreditService
from app.services.deploy_keys import DeployKeys
from app.services.repository import repository_of

# NULLS FIRST and LAST came with 3.30, RETURNING with 3.35.
TOO_NEW = re.compile(r"\bNULLS (FIRST|LAST)\b|^\s*(UPDATE|DELETE)\b.*\bRETURNING\b", re.IGNORECASE | re.DOTALL)


@pytest.fixture
def older_sqlite(client):
    def refuse(conn, cursor, statement, parameters, context, executemany):
        assert not TOO_NEW.search(statement), f"SQLite 3.26 doesn't understand: {statement}"

    event.listen(Engine, "before_cursor_execute", refuse)
    yield
    event.remove(Engine, "before_cursor_execute", refuse)


def in_session(work):
    async def run():
        async with session_scope() as session:
            return await work(session)

    return asyncio.run(run())


def test_the_identity_of_a_host_is_found(older_sqlite):
    where = repository_of("https://github.com/acme/shop")
    assert in_session(lambda session: DeployKeys(session, None)._known_host("team-a", where)) == ""


def test_credit_is_added_and_used(older_sqlite):
    async def work(session):
        wallet = CreditService(session)
        return [await wallet.topup("t1", 500), await wallet.debit("t1", 200), await wallet.adjust("t1", 5)]

    assert in_session(work) == [500, 300, 305]
