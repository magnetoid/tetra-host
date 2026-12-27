"""The panel runs on enterprise Linux 8, whose SQLite is 3.26. What came to SQLite later isn't used."""

import asyncio

from app.db import session_scope
from app.modules.billing.credits import CreditService
from app.services.deploy_keys import DeployKeys
from app.services.repository import repository_of


def in_session(work):
    async def run():
        async with session_scope() as session:
            return await work(session)

    return asyncio.run(run())


def test_the_identity_of_a_host_is_found(client, older_sqlite):
    where = repository_of("https://github.com/acme/shop")
    assert in_session(lambda session: DeployKeys(session, None)._known_host("team-a", where)) == ""


def test_credit_is_added_and_used(client, older_sqlite):
    async def work(session):
        wallet = CreditService(session)
        return [await wallet.topup("t1", 500), await wallet.debit("t1", 200), await wallet.adjust("t1", 5)]

    assert in_session(work) == [500, 300, 305]
