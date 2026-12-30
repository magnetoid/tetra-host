"""`/api/v1/console/projects/{slug}/cards/usage`: what the services of a project really use, for its Overview."""

import asyncio
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.db import session_scope
from app.models import (
    Environment,
    ManagedDatabase,
    PluginSwitch,
    UsageDay,
    UsageHour,
    WorkspaceApp,
)
from app.services.deployment_history import remove_app_data
from app.times import utc_now
from tests.deploy_fakes import host  # noqa: F401
from tests.test_console_projects import shop  # noqa: F401
from tests.test_usage_api import DAY, HOUR, NOW, USAGE, acme, add, today, use  # noqa: F401

CARD = "/cards/usage"
MB = 1_000_000
APP = {
    "name": "shop", "ref": "shop", "kind": "app", "environment": "Production", "memory": 400, "memoryMost": 600,
    "cpu": 50, "disk": 80, "traffic": 300,
}
# Stopped, which is known. Its disk wasn't measured yet, and it has no traffic of its own.
DATABASE = {
    "name": "orders", "ref": "shop-db", "kind": "database", "environment": "Production", "memory": 0, "memoryMost": 0,
    "cpu": 0, "disk": None, "traffic": None,
}


def test_a_day_of_every_service_in_the_order_of_the_list(shop, acme):  # noqa: F811
    listed = [s["name"] for s in shop.call("GET").json()["services"]]
    seen = shop.call("GET", CARD).json()
    assert [s["name"] for s in seen["services"]] == listed
    # Both are on record since the same moment here, so the name decides.
    assert seen["services"] == [DATABASE, APP]
    # A sum without the disk of the database would say too little. The traffic is that of the apps.
    assert seen["total"] == {"memory": 400, "cpu": 50, "disk": None, "traffic": 300}


def test_databases_go_with_their_plugin_as_in_the_list(shop, acme):  # noqa: F811
    add(PluginSwitch(plugin_key="databases", tenant_id=acme, enabled=False))
    assert shop.call("GET", CARD).json() == {"services": [APP], "total": None}


def test_one_app_alone_has_no_sum(shop, acme):  # noqa: F811
    assert shop.call("GET", CARD, app="shop").json() == {"services": [APP], "total": None}


def test_what_wasnt_measured_is_unknown(shop):  # noqa: F811
    [service] = shop.call("GET", CARD).json()["services"]
    assert {service[k] for k in ("memory", "memoryMost", "cpu", "disk", "traffic")} == {None}


def test_only_the_environment_that_is_asked_for(shop, acme):  # noqa: F811
    assert shop.call("POST", "/environments", {"name": "Staging"}).status_code == 201
    assert shop.call("GET", CARD, env="staging").json() == {"services": [], "total": None}
    assert shop.call("GET", CARD, env="staging", app="shop").status_code == 404
    assert shop.call("GET", CARD, env="gone").status_code == 404
    assert shop.call("GET", CARD, app="orders").status_code == 404


def test_nobody_else_sees_it(shop, acme):  # noqa: F811
    assert shop.call("GET", CARD, who=shop.people.other).status_code == 404
    assert shop.call("GET", CARD, who=shop.people.member).status_code == 200


def test_it_goes_with_its_plugin(shop, acme):  # noqa: F811
    add(PluginSwitch(plugin_key="usage", tenant_id=acme, enabled=False))
    answer = shop.call("GET", CARD)
    assert (answer.status_code, answer.json()["code"]) == (404, "plugin_disabled")


def added_at(stack: str, at: datetime) -> None:
    async def work():
        async with session_scope() as session:
            await session.execute(update(WorkspaceApp).where(WorkspaceApp.external_id == stack).values(created_at=at))

    asyncio.run(work())


def add_database(shop, team: str, at: datetime) -> None:  # noqa: F811
    async def work():
        async with session_scope() as session:
            place = await session.scalar(select(Environment.id).where(Environment.tenant_id == team))
            session.add(ManagedDatabase(
                tenant_id=team, name="fresh", engine="postgres", project="fresh-db", environment_id=place,
            ))

    asyncio.run(work())
    shop.call_api("GET", USAGE)  # Puts it on record.
    added_at("fresh-db", at)


@pytest.mark.parametrize("hours_ago, rounds, average", [
    (1, {1: 6, 0: 2}, 190 * MB),
    # What stood still after it was added used nothing then, which counts.
    (1, {1: 6}, 190 * MB * 6 / 8),
    (1, {}, 0),
    # Its builds failed for three days, so there was nothing that could stand still.
    (72, {1: 6, 0: 2}, 190 * MB),
    # It ran before the panel had it on record.
    (1, {3: 6, 2: 12, 1: 12, 0: 2}, 190 * MB),
])
def test_a_service_is_measured_from_the_moment_it_is_there(shop, acme, hours_ago, rounds, average):  # noqa: F811
    """The team is measured the whole day, and the hours before it was added say nothing about it."""
    add(*(use(UsageHour, acme, HOUR - ago, "*", 12, 0, 0, 0) for ago in range(1, 24)))
    add_database(shop, acme, NOW - timedelta(hours=hours_ago))
    add(*(
        use(UsageHour, acme, HOUR - ago, "fresh-db", count, 4 * count, 190 * MB * count, 210 * MB)
        for ago, count in rounds.items()
    ))
    fresh = next(s for s in shop.call("GET", CARD).json()["services"] if s["ref"] == "fresh-db")
    assert fresh["memory"] == round(average)
    assert fresh["memoryMost"] == (210 * MB if rounds else 0)


def test_what_ran_on_an_earlier_day_stood_still_since(shop, acme):  # noqa: F811
    add(*(use(UsageHour, acme, HOUR - ago, "*", 12, 0, 0, 0) for ago in range(1, 24)))
    add_database(shop, acme, NOW - timedelta(days=9))
    add(
        use(UsageDay, acme, DAY - 8, "fresh-db", 9, 9, 9 * MB, MB),
        use(UsageHour, acme, HOUR - 1, "fresh-db", 6, 24, 6 * 190 * MB, 210 * MB),
    )
    fresh = next(s for s in shop.call("GET", CARD).json()["services"] if s["ref"] == "fresh-db")
    assert fresh["memory"] == round(190 * MB * 6 / (23 * 12 + 2))


def test_what_ran_earlier_on_the_day_the_period_begins_stood_still_since(shop, acme):  # noqa: F811
    add(*(use(UsageHour, acme, HOUR - ago, "*", 12, 0, 0, 0) for ago in range(1, 24)))
    add_database(shop, acme, NOW - timedelta(days=9))
    began = HOUR - 23
    assert began // 24 == (began - 1) // 24, "both are on one day"
    add(
        use(UsageDay, acme, began // 24, "fresh-db", 12, 9, 9 * MB, MB),
        use(UsageHour, acme, began - 1, "fresh-db", 12, 9, 9 * MB, MB),
        use(UsageHour, acme, HOUR - 1, "fresh-db", 6, 24, 6 * 190 * MB, 210 * MB),
    )
    fresh = next(s for s in shop.call("GET", CARD).json()["services"] if s["ref"] == "fresh-db")
    assert fresh["memory"] == round(190 * MB * 6 / (23 * 12 + 2))


def test_the_days_of_a_week_before_it_was_there_dont_count_either(shop, acme):  # noqa: F811
    add_database(shop, acme, NOW - timedelta(hours=2))
    add(use(UsageDay, acme, DAY, "fresh-db", 5, 20, 5 * 190 * MB, 210 * MB))
    seen = shop.call_api("GET", USAGE).json()
    fresh = next(s for s in seen["projects"][0]["services"] if s["ref"] == "fresh-db")
    assert (fresh["memory"], fresh["cpu"]) == (190 * MB, 4)
    # The team's own average is over all of its rounds, as before.
    assert seen["memory"]["average"] == 800


def test_a_new_app_doesnt_get_the_use_of_a_removed_one(shop, acme):  # noqa: F811
    """Their team used it all the same, also when that name was removed twice in a day."""
    def remove_shop():
        async def work():
            async with session_scope() as session:
                await remove_app_data(session, acme, "shop")

        asyncio.run(work())
        added_at("shop", utc_now())

    def in_the_card():
        [app] = shop.call("GET", CARD, app="shop").json()["services"]
        return [app[k] for k in ("memory", "memoryMost", "cpu", "disk", "traffic")]

    remove_shop()
    assert in_the_card() == [None] * 5
    seen = shop.call_api("GET", USAGE).json()
    assert seen["removed"] == {"memory": 800, "cpu": 75, "traffic": 357}
    assert seen["disk"] == {"now": None, "missing": 2, "by": [None] * 5 + [100, 80]}
    assert shop.call_api("GET", f"{USAGE}?period=24h").json()["removed"] == {"memory": 400, "cpu": 50, "traffic": 300}

    add(use(UsageHour, acme, HOUR, "shop", 1, 10, 80, 80), use(UsageDay, acme, DAY, "shop", 1, 20, 200, 80, disk=5))
    remove_shop()
    assert in_the_card() == [None] * 5
    assert shop.call_api("GET", USAGE).json()["removed"] == {"memory": 810, "cpu": 76, "traffic": 357}
