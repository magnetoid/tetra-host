"""`/api/v1/console/projects/{slug}/mail`: the mail domains of a project."""

import asyncio

from sqlalchemy import select, update

from app.db import session_scope
from app.models import Domain, Tenant, TenantResource, WorkspaceProject
from app.models.domain import DOMAIN_VERIFIED
from app.modules.mail.api import SILENT
from tests.deploy_fakes import host  # noqa: F401
from tests.mail_fakes import cloudflare, mailcow  # noqa: F401
from tests.plugin_people import team_id
from tests.test_console_projects import shop  # noqa: F401
from tests.test_mail_limits import _plan
from tests.test_mail_roles import _events, _own

FREE, TAKEN = "free.example", "theirs.example"


def names(listed: list[dict]) -> list[str]:
    return [d["name"] for d in listed]


def own(slug: str, *domains: str, zone: str = "") -> None:
    asyncio.run(_own(slug, domains=domains, zone=zone))


def address(shop, hostname: str) -> None:  # noqa: F811
    async def add():
        async with session_scope() as session:
            session.add(Domain(
                tenant_id=await team_id("acme"), project=shop.made["app"], hostname=hostname,
                status=DOMAIN_VERIFIED, token="t",
            ))

    asyncio.run(add())


def second_project() -> str:
    """Another project of the same team, Blog. The start of its addresses."""

    async def add():
        async with session_scope() as session:
            session.add(WorkspaceProject(tenant_id=await team_id("acme"), slug="blog", name="Blog"))

    asyncio.run(add())
    return "/console/projects/blog"


def test_a_domain_of_no_project_is_taken_in_and_let_go(shop, mailcow, cloudflare):  # noqa: F811
    mailcow.add_domain(FREE)
    mailcow.add_mailbox(f"ann@{FREE}")
    mailcow.add_domain(TAKEN)
    own("acme", FREE)
    own("other", TAKEN)

    listed = shop.call("GET", "/mail")
    assert listed.status_code == 200, listed.text
    assert listed.json() == {
        "domains": [],
        "unlinked": [{"name": FREE, "active": True, "mailboxes": 1, "aliases": 0, "keptHere": False, "byHand": False}],
        "canSetUp": [],
    }
    assert shop.call("POST", f"/mail/{FREE}/move").status_code == 200
    listed = shop.call("GET", "/mail").json()
    assert (names(listed["domains"]), listed["unlinked"]) == ([FREE], [])
    assert shop.call("DELETE", f"/mail/{FREE}").status_code == 204
    # Taking it out of the project leaves the mail alone.
    assert FREE in mailcow.domains
    assert names(shop.call("GET", "/mail").json()["unlinked"]) == [FREE]
    assert {"mail.project_add", "mail.project_remove"} <= {e[0] for e in _events()}


def test_another_teams_domain_is_as_if_it_wasnt_there(shop, mailcow, cloudflare):  # noqa: F811
    mailcow.add_domain(TAKEN)
    own("other", TAKEN)
    assert shop.call("POST", f"/mail/{TAKEN}/move").status_code == 404
    assert shop.call("DELETE", f"/mail/{TAKEN}").status_code == 404
    assert shop.call("GET", "/mail", who=shop.people.other).status_code == 404


def test_the_platforms_own_team_isnt_offered_a_customers_domain(shop, mailcow, cloudflare):  # noqa: F811
    """It may see all mail, and what was there before the panel belongs to no team."""
    mailcow.add_domain("before.example")
    mailcow.add_domain(TAKEN)
    own("other", TAKEN)

    async def make_platform():
        async with session_scope() as session:
            await session.execute(update(Tenant).where(Tenant.slug == "acme").values(is_platform_scope=True))

    asyncio.run(make_platform())
    assert names(shop.call("GET", "/mail").json()["unlinked"]) == ["before.example"]
    assert shop.call("POST", f"/mail/{TAKEN}/move").status_code == 404
    assert shop.call("POST", "/mail/before.example/move").status_code == 200
    assert names(shop.call("GET", "/mail").json()["domains"]) == ["before.example"]


def test_a_domain_of_another_project_stays_there(shop, mailcow, cloudflare):  # noqa: F811
    mailcow.add_domain(FREE)
    own("acme", FREE)

    async def elsewhere():
        async with session_scope() as session:
            await session.execute(
                update(TenantResource).where(TenantResource.external_id == FREE).values(project_id="another")
            )

    asyncio.run(elsewhere())
    listed = shop.call("GET", "/mail").json()
    assert listed["domains"] == [] and listed["unlinked"] == []
    refused = shop.call("POST", f"/mail/{FREE}/move")
    assert (refused.status_code, refused.json()["detail"]) == (409, "This domain's mail belongs to another project.")
    assert shop.call("DELETE", f"/mail/{FREE}").status_code == 404


def test_mail_can_be_set_up_on_what_opens_the_projects_apps(shop, mailcow, cloudflare):  # noqa: F811
    cloudflare.add_zone("z1", "shop.example")
    own("acme", zone="z1")
    asyncio.run(_plan("acme", mailboxes=5, storage_mb=5120))
    address(shop, "www.shop.example")
    address(shop, "elsewhere.example")
    assert shop.call("GET", "/mail").json()["canSetUp"] == ["elsewhere.example", "shop.example"]

    made = shop.call_api("POST", "/mail/domains", {"domain": "shop.example", "project": "shop"})
    assert made.status_code == 200, made.text
    listed = shop.call("GET", "/mail").json()
    assert names(listed["domains"]) == ["shop.example"]
    assert listed["domains"][0]["keptHere"] is True
    assert listed["canSetUp"] == ["elsewhere.example"]


def test_all_mail_on_the_projects_domains_is_there_by_itself(shop, mailcow, cloudflare):  # noqa: F811
    cloudflare.add_zone("z1", "shop.example")
    for name in ("shop.example", "news.shop.example", "workshop.example", FREE):
        mailcow.add_domain(name)
    own("acme", "shop.example", "news.shop.example", "workshop.example", FREE, zone="z1")
    address(shop, "www.shop.example")
    listed = shop.call("GET", "/mail").json()
    assert names(listed["domains"]) == ["news.shop.example", "shop.example"]
    assert {d["byHand"] for d in listed["domains"]} == {False}
    assert names(listed["unlinked"]) == [FREE, "workshop.example"]
    # It isn't there by hand, so it can't be taken out by hand.
    assert shop.call("DELETE", "/mail/shop.example").status_code == 404


def test_mail_that_is_in_a_project_by_itself_isnt_offered_to_another(shop, mailcow, cloudflare):  # noqa: F811
    cloudflare.add_zone("z1", "shop.example")
    mailcow.add_domain("shop.example")
    mailcow.add_domain(FREE)
    own("acme", "shop.example", FREE, zone="z1")
    address(shop, "www.shop.example")
    blog = second_project()

    listed = shop.call_api("GET", f"{blog}/mail").json()
    assert (listed["domains"], names(listed["unlinked"])) == ([], [FREE])
    refused = shop.call_api("POST", f"{blog}/mail/shop.example/move")
    assert (refused.status_code, refused.json()["detail"]) == (409, "This domain's mail belongs to another project.")
    assert names(shop.call("GET", "/mail").json()["domains"]) == ["shop.example"]


def test_an_unknown_project_makes_no_domain(shop, mailcow, cloudflare):  # noqa: F811
    address(shop, "shop.example")
    refused = shop.call_api("POST", "/mail/domains", {"domain": "shop.example", "project": "nothere"})
    assert refused.status_code == 404 and mailcow.domains == {}


def test_a_member_can_look_but_not_change(shop, mailcow, cloudflare):  # noqa: F811
    mailcow.add_domain(FREE)
    own("acme", FREE)
    member = shop.people.member
    assert shop.call("GET", "/mail", who=member).status_code == 200
    assert shop.call("POST", f"/mail/{FREE}/move", who=member).status_code == 403
    shop.call("POST", f"/mail/{FREE}/move")
    assert shop.call("DELETE", f"/mail/{FREE}", who=member).status_code == 403


def test_a_silent_mail_server_is_said_plainly(shop, mailcow, cloudflare):  # noqa: F811
    mailcow.silent = True
    answer = shop.call("GET", "/mail")
    assert (answer.status_code, answer.json()["detail"]) == (503, "Mail can't be reached right now.")


def test_deleting_the_project_leaves_its_mail_to_the_team(shop, mailcow, cloudflare):  # noqa: F811
    mailcow.add_domain(FREE)
    own("acme", FREE)
    made = shop.call_api("POST", "/teams/acme/projects", {"name": "Second"})
    assert made.status_code in (200, 201), made.text
    second = made.json()["slug"]
    assert shop.call_api("POST", f"/console/projects/{second}/mail/{FREE}/move").status_code == 200
    assert shop.call_api("DELETE", f"/teams/acme/projects/{second}").status_code in (200, 204)

    async def project():
        async with session_scope() as session:
            return await session.scalar(select(TenantResource.project_id).where(TenantResource.external_id == FREE))

    assert asyncio.run(project()) is None
    assert names(shop.call("GET", "/mail").json()["unlinked"]) == [FREE]


def test_an_open_page_doesnt_ask_the_mail_server_each_time(shop, mailcow, cloudflare):  # noqa: F811
    """It is read every half minute. What is changed asks the mail server itself."""
    mailcow.add_domain(FREE)
    own("acme", FREE)

    def asked_anew() -> list[bool]:
        found = [kwargs.get("refresh", False) for name, _, kwargs in mailcow.calls if name == "list_domains"]
        mailcow.calls.clear()
        return found

    asked_anew()
    shop.call("GET", "/mail")
    assert asked_anew() == [False]
    shop.call("POST", f"/mail/{FREE}/move")
    assert asked_anew() == [True]


def test_an_open_page_doesnt_wait_long_for_the_mail_server(shop, mailcow, cloudflare, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.modules.mail.project_api.PATIENCE", 0.05)
    mailcow.delay = 0.5
    answer = shop.call("GET", "/mail")
    assert (answer.status_code, answer.json()["detail"]) == (503, SILENT)


def test_a_part_of_a_domain_brings_nothing_of_the_whole(shop, mailcow, cloudflare):  # noqa: F811
    """portal.shop.example is a project of its own: the mail and the DNS of shop.example aren't its."""
    cloudflare.add_zone("z1", "shop.example")
    for name in ("shop.example", "news.portal.shop.example"):
        mailcow.add_domain(name)
    own("acme", "shop.example", "news.portal.shop.example", zone="z1")
    address(shop, "portal.shop.example")
    blog = second_project()

    listed = shop.call("GET", "/mail").json()
    assert (names(listed["domains"]), names(listed["unlinked"])) == (["news.portal.shop.example"], ["shop.example"])
    assert listed["canSetUp"] == ["portal.shop.example"]
    dns = shop.call("GET", "/dns").json()
    assert (dns["domains"], dns["unlinked"], dns["open"]) == ([], ["shop.example"], None)

    # The project that it does belong to takes both.
    assert shop.call_api("POST", f"{blog}/mail/shop.example/move").status_code == 200
    assert shop.call_api("POST", f"{blog}/dns/shop.example/move").status_code == 204
    assert names(shop.call_api("GET", f"{blog}/mail").json()["domains"]) == ["shop.example"]
    assert names(shop.call_api("GET", f"{blog}/dns").json()["domains"]) == ["shop.example"]
    listed = shop.call("GET", "/mail").json()
    assert (names(listed["domains"]), listed["unlinked"]) == (["news.portal.shop.example"], [])
    dns = shop.call("GET", "/dns").json()
    assert (dns["domains"], dns["unlinked"]) == ([], [])
