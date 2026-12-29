"""`/api/v1/console/projects/{slug}/cards/usage`: what the services of a project really use, for its Overview."""

from app.models import PluginSwitch
from tests.deploy_fakes import host  # noqa: F401
from tests.test_console_projects import shop  # noqa: F401
from tests.test_usage_api import acme, add, today  # noqa: F401

CARD = "/cards/usage"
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
