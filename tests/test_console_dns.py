"""`/api/v1/console/projects/{slug}/dns`, and what each DNS record is for."""

import asyncio

import pytest
from sqlalchemy import update

from app.db import session_scope
from app.models import Tenant
from app.modules.domains import dns_lookup
from app.services.cloudflare import normalize_zone
from tests.deploy_fakes import host  # noqa: F401
from tests.mail_fakes import cloudflare, mailcow  # noqa: F401
from tests.test_console_mail import address, own, second_project
from tests.test_console_projects import shop  # noqa: F401


@pytest.fixture(autouse=True)
def name_servers(monkeypatch):
    """What the internet has. None: DNS doesn't answer."""
    now: dict[str, list[str] | None] = {}

    async def look_up(kind, name):
        assert kind == "NS"
        if now.get(name, []) is None:
            raise dns_lookup.DnsSilent
        return now.get(name, [])

    monkeypatch.setattr(dns_lookup, "look_up", look_up)
    return now


def listed(shop, **params) -> dict:  # noqa: F811
    answer = shop.call("GET", "/dns", **params)
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_domains_that_open_apps_are_there_by_themselves(shop, mailcow, cloudflare, name_servers):  # noqa: F811
    cloudflare.add_zone("z1", "shop.example")
    cloudflare.add_zone("z2", "spare.example")
    cloudflare.add_zone("z3", "theirs.example")
    own("acme", zone="z1")
    own("acme", zone="z2")
    own("other", zone="z3")
    address(shop, "www.shop.example")
    address(shop, "elsewhere.example")
    name_servers["shop.example"] = ["B.ns.example.", "a.ns.example."]
    name_servers["elsewhere.example"] = None

    body = listed(shop)
    assert body["domains"] == [
        {"name": "elsewhere.example", "kept": "elsewhere", "byHand": False},
        {"name": "shop.example", "kept": "cloudflare", "byHand": False},
    ]
    assert body["unlinked"] == ["spare.example"]
    assert body["open"]["name"] == "elsewhere.example" and body["open"]["nameServersNow"] is None
    place = listed(shop, domain="shop.example")["open"]
    assert (place["active"], place["nameServersNow"]) == (True, ["a.ns.example", "b.ns.example"])


def test_a_spare_domain_is_taken_in_and_let_go(shop, mailcow, cloudflare):  # noqa: F811
    cloudflare.add_zone("z2", "spare.example")
    cloudflare.add_zone("z3", "theirs.example")
    own("acme", zone="z2")
    own("other", zone="z3")
    member = shop.people.member
    assert shop.call("POST", "/dns/spare.example/move", who=member).status_code == 403
    assert shop.call("POST", "/dns/theirs.example/move").status_code == 404
    assert shop.call("POST", "/dns/spare.example/move").status_code == 204
    assert listed(shop)["domains"] == [{"name": "spare.example", "kept": "cloudflare", "byHand": True}]
    assert shop.call("DELETE", "/dns/spare.example", who=member).status_code == 403
    assert shop.call("DELETE", "/dns/spare.example").status_code == 204
    assert listed(shop)["unlinked"] == ["spare.example"]
    assert shop.call("GET", "/dns", who=shop.people.other).status_code == 404


def test_a_domain_another_project_uses_stays_there(shop, mailcow, cloudflare):  # noqa: F811
    cloudflare.add_zone("z1", "shop.example")
    own("acme", zone="z1")
    address(shop, "www.shop.example")
    blog = second_project()

    assert shop.call_api("GET", f"{blog}/dns").json()["unlinked"] == []
    refused = shop.call_api("POST", f"{blog}/dns/shop.example/move")
    assert (refused.status_code, refused.json()["detail"]) == (409, "This domain belongs to another project.")
    assert shop.call_api("GET", f"{blog}/dns").json()["domains"] == []


def test_the_platforms_own_team_isnt_offered_a_customers_zone(shop, mailcow, cloudflare):  # noqa: F811
    cloudflare.add_zone("z2", "before.example")
    cloudflare.add_zone("z3", "theirs.example")
    own("other", zone="z3")

    async def make_platform():
        async with session_scope() as session:
            await session.execute(update(Tenant).where(Tenant.slug == "acme").values(is_platform_scope=True))

    asyncio.run(make_platform())
    assert listed(shop)["unlinked"] == ["before.example"]
    assert shop.call("POST", "/dns/theirs.example/move").status_code == 404
    assert shop.call("POST", "/dns/before.example/move").status_code == 204


def test_each_record_says_what_it_is_for_and_where_that_is_managed(shop, mailcow, cloudflare):  # noqa: F811
    cloudflare.add_zone("z1", "shop.example")
    mailcow.add_domain("shop.example")
    own("acme", "shop.example", zone="z1")
    address(shop, "www.shop.example")
    app = shop.made["app"]
    for kind, name, content in [
        ("CNAME", "www.shop.example", "target.example"),
        ("TXT", "_tetra-challenge.www.shop.example", "t"),
        ("MX", "shop.example", "mail.platform.example"),
        ("TXT", "shop.example", '"v=spf1 -all"'),
        ("TXT", "dkim._domainkey.shop.example", "v=DKIM1"),
        ("TXT", "_dmarc.shop.example", "v=DMARC1"),
        ("TXT", "shop.example", "some-other-service=1"),
        ("A", "old.shop.example", "192.0.2.1"),
    ]:
        cloudflare.add_record("z1", kind, name, content)
    records = shop.call_api("GET", "/dns?zone=z1").json()["records"]
    uses = [(r["use"] or {}).get("kind") for r in records]
    assert uses == ["app", "proof", "mail", "mail", "mail", "mail", None, None]
    assert records[0]["use"]["path"] == f"/projects/shop/apps/{app}/domains"
    assert records[0]["use"]["label"].endswith("in Shop")
    assert records[2]["use"]["path"] == "/projects/shop/mail?mail=shop.example"


def test_a_silent_mail_server_doesnt_hide_the_records(shop, mailcow, cloudflare):  # noqa: F811
    cloudflare.add_zone("z1", "shop.example")
    cloudflare.add_record("z1", "MX", "shop.example", "mail.platform.example")
    own("acme", zone="z1")
    mailcow.silent = True
    answer = shop.call_api("GET", "/dns?zone=z1").json()
    assert [r["use"] for r in answer["records"]] == [None]


def test_cloudflares_name_servers_are_kept():
    zone = normalize_zone({"id": "z", "name": "shop.example", "status": "pending", "name_servers": ["Ada.ns.cloudflare.com"]})
    assert zone.name_servers == ["ada.ns.cloudflare.com"]
    assert normalize_zone({"id": "z", "name_servers": None}).name_servers == []
