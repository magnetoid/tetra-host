"""Mail is set up only on a domain the team has in Domains. The one Mailcow is shared, so a
team must not be able to take a name another team needs, or learn who has it."""

import asyncio

from app.config import get_settings
from app.db import session_scope
from app.models import Domain, Tenant, TenantResource
from app.models.domain import DOMAIN_PENDING, DOMAIN_VERIFIED
from app.models.tenant_resource import (
    PROVIDER_CLOUDFLARE,
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_DNS_ZONE,
    RESOURCE_TYPE_MAIL_DOMAIN,
)
from tests.mail_fakes import cloudflare, mailcow  # noqa: F401 (fixtures)
from tests.plugin_people import seed_people, team_id

URL = "/api/v1/mail/domains"
NOT_YOURS = "Add this domain under Domains first."
TAKEN = "This domain already has mail set up."


async def _give(slug: str, *, zone: str = "", mail: str = "", address: str = "", verified: bool = True) -> None:
    team = await team_id(slug)
    async with session_scope() as session:
        if zone:
            session.add(TenantResource(tenant_id=team, provider=PROVIDER_CLOUDFLARE, resource_type=RESOURCE_TYPE_DNS_ZONE, external_id=zone, display_name=zone))
        if mail:
            session.add(TenantResource(tenant_id=team, provider=PROVIDER_MAILCOW, resource_type=RESOURCE_TYPE_MAIL_DOMAIN, external_id=mail, display_name=mail))
        if address:
            session.add(Domain(tenant_id=team, project="shop", hostname=address, status=DOMAIN_VERIFIED if verified else DOMAIN_PENDING, token="t"))


def test_needs_the_domain_in_domains(client, mailcow, cloudflare):  # noqa: F811
    people = seed_people(client)
    answer = client.post(URL, headers=people.owner, json={"domain": "acme.example"})
    assert (answer.status_code, answer.json()["detail"]) == (403, NOT_YOURS)
    assert mailcow.domains == {}
    setup = client.get(f"{URL}/acme.example/setup", headers=people.member).json()
    assert setup == {"allowed": False, "reason": NOT_YOURS}


def test_own_zone_and_a_subdomain_of_it_are_allowed(client, mailcow, cloudflare):  # noqa: F811
    people = seed_people(client)
    cloudflare.add_zone("z1", "acme.example")
    asyncio.run(_give("acme", zone="z1"))
    assert client.get(f"{URL}/news.acme.example/setup", headers=people.member).json() == {"allowed": True, "reason": ""}
    for name in ("acme.example", "news.acme.example"):
        assert client.post(URL, headers=people.owner, json={"domain": name}).status_code == 200
    assert sorted(mailcow.domains) == ["acme.example", "news.acme.example"]


def test_verified_address_is_allowed_and_a_pending_one_is_not(client, mailcow, cloudflare):  # noqa: F811
    people = seed_people(client)
    asyncio.run(_give("acme", address="shop.acme.example"))
    asyncio.run(_give("acme", address="wait.acme.example", verified=False))
    assert client.post(URL, headers=people.owner, json={"domain": "shop.acme.example"}).status_code == 200
    answer = client.post(URL, headers=people.owner, json={"domain": "wait.acme.example"})
    assert (answer.status_code, answer.json()["detail"]) == (403, NOT_YOURS)
    # An address proves that name only, not the domain above it.
    assert client.post(URL, headers=people.owner, json={"domain": "acme.example"}).status_code == 403


def test_other_teams_domain_is_refused_without_naming_it(client, mailcow, cloudflare):  # noqa: F811
    people = seed_people(client)
    cloudflare.add_zone("z9", "other.example")
    asyncio.run(_give("other", zone="z9", mail="other.example"))
    mailcow.add_domain("other.example")
    answer = client.post(URL, headers=people.owner, json={"domain": "other.example"})
    assert (answer.status_code, answer.json()["detail"]) == (403, NOT_YOURS)
    # A team with the zone, where Mailcow already has the name for someone else.
    cloudflare.add_zone("z1", "acme.example")
    asyncio.run(_give("acme", zone="z1"))
    mailcow.add_domain("acme.example")
    answer = client.post(URL, headers=people.owner, json={"domain": "acme.example"})
    assert (answer.status_code, answer.json()["detail"]) == (409, TAKEN)
    assert "Other" not in answer.text and "other" not in answer.text
    assert client.get(f"{URL}/acme.example/setup", headers=people.owner).json() == {"allowed": False, "reason": TAKEN}


def _set_up(client, people, cloudflare, monkeypatch) -> dict[tuple[str, str], str]:  # noqa: F811
    monkeypatch.setattr(get_settings(), "mail_hostname", "mail.platform.example")
    answer = client.post(URL, headers=people.owner, json={"domain": "acme.example"})
    assert answer.status_code == 200, answer.text
    return {(r["record_type"], r["name"]): r["status"] for r in answer.json()["dns_records"]}


def test_mail_that_goes_elsewhere_is_left_alone(client, mailcow, cloudflare, monkeypatch):  # noqa: F811
    """A second SPF makes both fail, and a second MX takes mail to a server without its mailboxes."""
    people = seed_people(client)
    cloudflare.add_zone("z1", "acme.example")
    asyncio.run(_give("acme", zone="z1"))
    cloudflare.add_record("z1", "MX", "acme.example", "smtp.google.com", priority=1)
    cloudflare.add_record("z1", "TXT", "acme.example", "v=spf1 include:_spf.google.com ~all")
    report = _set_up(client, people, cloudflare, monkeypatch)
    added = [(r.type, r.name) for r in cloudflare.records["z1"][2:]]
    assert added == [("TXT", "dkim._domainkey.acme.example")]
    assert report[("MX", "acme.example")] == report[("TXT", "acme.example")] == "skipped"


def test_spf_is_not_added_beside_another_providers_mx(client, mailcow, cloudflare, monkeypatch):  # noqa: F811
    """Ours would say that the other provider's servers may not send for the domain."""
    people = seed_people(client)
    cloudflare.add_zone("z1", "acme.example")
    asyncio.run(_give("acme", zone="z1"))
    cloudflare.add_record("z1", "MX", "acme.example", "smtp.google.com", priority=1)
    _set_up(client, people, cloudflare, monkeypatch)
    assert [r.name for r in cloudflare.records["z1"]] == ["acme.example", "dkim._domainkey.acme.example"]
    # "Add missing records" goes by the same rule.
    assert client.post(f"{URL}/acme.example/records", headers=people.owner).status_code == 200
    assert len(cloudflare.records["z1"]) == 2


def test_an_unreadable_zone_gets_no_records_and_the_domain_is_still_set_up(client, mailcow, cloudflare, monkeypatch):  # noqa: F811
    people = seed_people(client)
    cloudflare.add_zone("z1", "acme.example")
    asyncio.run(_give("acme", zone="z1"))
    cloudflare.records_unreadable = True
    report = _set_up(client, people, cloudflare, monkeypatch)
    assert set(report.values()) == {"skipped"} and cloudflare.records["z1"] == []
    assert "acme.example" in mailcow.domains


def test_platform_team_needs_nothing(client, mailcow, cloudflare):  # noqa: F811
    people = seed_people(client)

    async def platform_scope() -> None:
        async with session_scope() as session:
            team = await session.get(Tenant, await team_id("acme"))
            team.is_platform_scope = True

    asyncio.run(platform_scope())
    assert client.post(URL, headers=people.owner, json={"domain": "anything.example"}).status_code == 200
