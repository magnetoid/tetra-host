"""`/api/v1/console/projects/{slug}/domains`: the addresses of an app in a project."""

import asyncio

import pytest

from app.config import get_settings
from app.db import session_scope
from app.models import Domain
from app.models.deployment import BUILDER_IMPORT
from app.models.domain import DOMAIN_VERIFIED
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import never_live, shop  # noqa: F401


def test_the_addresses_of_the_main_app(client, shop):  # noqa: F811
    empty = shop.call("GET", "/domains").json()
    assert empty == {
        "app": "shop", "addresses": [], "automatic": "shop.apps.example", "canAdd": True, "note": "",
    }
    added = shop.call("POST", "/domains", {"app": "shop", "hostname": "WWW.Acme.example"})
    assert added.status_code == 201, added.text
    address = added.json()
    assert address["hostname"] == "www.acme.example"
    assert (address["state"], address["points_here"], address["certificate"]) == ("waiting", None, "none")
    assert address["reason"].startswith("Add the TXT record")
    assert address["txt_name"] == "_tetra-challenge.www.acme.example" and address["txt_value"]
    assert address["cname_target"] == "shop.apps.example"
    assert shop.call("GET", "/domains").json()["addresses"] == [address]
    assert client.get("/api/v1/domains", headers=shop.people.owner).json() == [address]


def test_the_addresses_under_one_domain(client, shop):  # noqa: F811
    for hostname in ("acme.example", "www.acme.example", "notacme.example"):
        assert shop.call("POST", "/domains", {"app": "shop", "hostname": hostname}).status_code == 201
    seen = client.get("/api/v1/domains", headers=shop.people.owner, params={"under": "Acme.example"})
    assert {d["hostname"] for d in seen.json()} == {"acme.example", "www.acme.example"}


def test_members_look_but_do_not_add(shop):  # noqa: F811
    member = shop.people.member
    seen = shop.call("GET", "/domains", who=member)
    assert (seen.status_code, seen.json()["canAdd"]) == (200, False)
    body = {"app": "shop", "hostname": "www.acme.example"}
    assert shop.call("POST", "/domains", body, who=member).status_code == 403


def test_another_team_gets_404(shop):  # noqa: F811
    body = {"app": "shop", "hostname": "www.acme.example"}
    assert shop.call("GET", "/domains", who=shop.people.other).status_code == 404
    assert shop.call("POST", "/domains", body, who=shop.people.other).status_code == 404
    shop.call("POST", "/domains", body)
    assert shop.call("GET", "/domains").json()["addresses"] != []


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"app": "shop", "hostname": "no"}, 422),
        ({"app": "other", "hostname": "www.acme.example"}, 404),
    ],
)
def test_refusals(shop, body, status):  # noqa: F811
    assert shop.call("POST", "/domains", body).status_code == status


def test_a_preview_cannot_have_its_own(client, shop):  # noqa: F811
    from app.modules.deploys.service import DeploysService
    from tests.deploy_fakes import GIT, settled
    from tests.plugin_people import team_id

    async def preview():
        await DeploysService(None).deploy_preview_for_tenant(
            await team_id("acme"), git_url=GIT, branch="new", project="shop", port=3000
        )
        await settled()

    asyncio.run(preview())
    envs = [e["slug"] for e in shop.call("GET").json()["environments"]]
    slug = next(e for e in envs if e.startswith("preview"))
    seen = shop.call("GET", "/domains", env=slug).json()
    assert (seen["canAdd"], seen["note"]) == (False, "A preview only has its automatic address.")
    assert seen["automatic"] == "shop-git-new.apps.example"
    body = {"app": "shop-git-new", "hostname": "www.acme.example"}
    refused = shop.call("POST", "/domains", body, env=slug)
    assert (refused.status_code, refused.json()["detail"]) == (409, "A preview only has its automatic address.")


def test_an_imported_app_says_why_not(shop):  # noqa: F811
    from app.models import Deployment

    async def imported():
        async with session_scope() as session:
            row = await session.get(Deployment, shop.made["deploymentId"])
            row.builder = BUILDER_IMPORT

    asyncio.run(imported())
    seen = shop.call("GET", "/domains").json()
    assert (seen["canAdd"], seen["note"]) == (
        False, "This app was imported. Its addresses are still set up on the server.",
    )


@pytest.mark.parametrize("what", ["the service", "the project"])
def test_the_route_of_an_app_that_never_ran_goes_with_it(client, shop, monkeypatch, what):  # noqa: F811
    """Its address was connected while it was deployed for the first time. Left there, it would lead to
    the next app of this name."""
    name = never_live(client, shop)

    async def connected() -> None:
        team = await team_id("acme")
        async with session_scope() as session:
            session.add(Domain(tenant_id=team, project=name, hostname="new.acme.example", status=DOMAIN_VERIFIED))

    asyncio.run(connected())
    monkeypatch.setattr(get_settings(), "edge_network", "tetra-edge")
    shop.host.did = []
    page = f"/api/v1/console/projects/{name}"
    if what == "the service":
        (service,) = client.get(page, headers=shop.people.owner).json()["services"]
        page += f"/services/{service['id']}"
    answer = client.delete(page, headers=shop.people.owner, params={"env": "production", "confirm": name})
    assert answer.status_code == 204, answer.text
    assert ("down", f"{name}_domains") in shop.host.did
    assert client.get("/api/v1/domains", headers=shop.people.owner).json() == []


def test_a_project_without_an_app(client, shop):  # noqa: F811
    made = client.post("/api/v1/teams/acme/projects", headers=shop.people.owner, json={"name": "Empty"})
    assert made.status_code in (200, 201), made.text
    seen = client.get("/api/v1/console/projects/empty/domains", headers=shop.people.owner)
    assert seen.json() == {
        "app": None, "addresses": [], "automatic": None, "canAdd": False,
        "note": "Add an app first. A domain opens an app.",
    }
