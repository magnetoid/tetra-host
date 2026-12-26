"""Mail is set up only on a domain the team has in Domains. The one Mailcow is shared, so a
team must not be able to take a name another team needs, or learn who has it."""

import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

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
from app.services.http import ProviderAPIError
from app.services.mailcow import MailcowClient
from tests.mail_fakes import cloudflare, mailcow  # noqa: F401 (fixtures)
from tests.plugin_people import seed_people, team_id
from tests.test_mail_limits import _plan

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


async def _mail_rows(domain: str) -> list[str]:
    async with session_scope() as session:
        return list(await session.scalars(
            select(TenantResource.tenant_id).where(
                TenantResource.resource_type == RESOURCE_TYPE_MAIL_DOMAIN, TenantResource.external_id == domain
            )
        ))


def test_the_domain_is_saved_before_the_slow_steps(client, mailcow, cloudflare, monkeypatch):  # noqa: F811
    """What follows asks Mailcow and Cloudflare for seconds, in which nobody else could write."""
    people = seed_people(client)
    asyncio.run(_give("acme", address="acme.example"))
    seen = []

    async def generate_dkim(self, domain):
        seen.extend(await _mail_rows(domain))

    monkeypatch.setattr(MailcowClient, "generate_dkim", generate_dkim)
    assert client.post(URL, headers=people.owner, json={"domain": "acme.example"}).status_code == 200
    assert seen == [asyncio.run(team_id("acme"))]


def test_a_domain_that_cant_be_saved_is_not_left_in_mailcow(client, mailcow, cloudflare, monkeypatch):  # noqa: F811
    people = seed_people(client)
    asyncio.run(_give("acme", address="acme.example"))
    commit = AsyncSession.commit

    async def failing(self):
        if any(isinstance(new, TenantResource) for new in self.new):
            raise OperationalError("INSERT", {}, Exception("database is locked"))
        await commit(self)

    monkeypatch.setattr(AsyncSession, "commit", failing)
    with pytest.raises(OperationalError):
        client.post(URL, headers=people.owner, json={"domain": "acme.example"})
    assert mailcow.domains == {}


def _answer_is_lost(monkeypatch, name: str) -> None:
    """Mailcow does what it was asked, and its answer never comes."""
    does = getattr(MailcowClient, name)

    async def lost(self, *args, **kwargs):
        await does(self, *args, **kwargs)
        raise ProviderAPIError(service="Mailcow", message="Mailcow request failed.")

    monkeypatch.setattr(MailcowClient, name, lost)


def test_a_domain_made_without_an_answer_is_the_teams(client, mailcow, cloudflare, monkeypatch):  # noqa: F811
    people = seed_people(client)
    asyncio.run(_give("acme", address="acme.example"))
    _answer_is_lost(monkeypatch, "create_domain")
    answer = client.post(URL, headers=people.owner, json={"domain": "acme.example"})
    assert answer.status_code == 200, answer.text
    assert asyncio.run(_mail_rows("acme.example")) == [asyncio.run(team_id("acme"))]


def test_a_domain_that_was_not_made_is_not_the_teams(client, mailcow, cloudflare, monkeypatch):  # noqa: F811
    people = seed_people(client)
    asyncio.run(_give("acme", address="acme.example"))

    async def failed(self, *args, **kwargs):
        raise ProviderAPIError(service="Mailcow", message="Mailcow request failed.")

    monkeypatch.setattr(MailcowClient, "create_domain", failed)
    assert client.post(URL, headers=people.owner, json={"domain": "acme.example"}).status_code == 502
    assert asyncio.run(_mail_rows("acme.example")) == []


def test_a_mailbox_made_without_an_answer_shows_its_password(client, mailcow, cloudflare, monkeypatch):  # noqa: F811
    people = seed_people(client)
    asyncio.run(_give("acme", mail="acme.example"))
    asyncio.run(_plan("acme", mailboxes=9, storage_mb=9000))
    mailcow.add_domain("acme.example")
    mailcow.add_mailbox("old@acme.example")
    _answer_is_lost(monkeypatch, "create_mailbox")

    def make(local: str):
        return client.post("/api/v1/mail/mailboxes", headers=people.owner, json={"local_part": local, "domain": "acme.example", "quota_mb": 256})

    answer = make("new")
    assert answer.status_code == 200, answer.text
    given = [kwargs["password"] for name, _, kwargs in mailcow.calls if name == "create_mailbox"]
    assert given == [answer.json()["password"]]
    # One that was there before was not made now: the password shown would not open it.
    assert make("old").status_code == 502


def test_mail_stops_only_when_the_mailboxes_are_gone(client, mailcow, cloudflare, monkeypatch):  # noqa: F811
    people = seed_people(client)
    for name in ("acme.example", "shop.acme.example"):
        mailcow.add_domain(name)
        asyncio.run(_give("acme", mail=name))
    for address in ("ann@acme.example", "bob@acme.example", "eve@shop.acme.example"):
        mailcow.add_mailbox(address)

    def stop():
        return client.delete(f"{URL}/acme.example", headers=people.owner)

    answer = stop()
    assert (answer.status_code, answer.json()["detail"]) == (
        409, "acme.example still has 2 mailboxes. Delete them first, then stop its mail.",
    )
    assert len(mailcow.mailboxes) == 3 and "acme.example" in mailcow.domains
    assert client.delete("/api/v1/mail/mailboxes/bob@acme.example", headers=people.owner).status_code == 200
    assert stop().json()["detail"] == "acme.example still has 1 mailbox. Delete it first, then stop its mail."
    mailcow.mailboxes.clear()

    async def refuses(self, domain):
        raise ProviderAPIError(service="Mailcow", message=f"domain_not_empty {domain}", status_code=422)

    # Mailcow counts meeting rooms too, which its list of mailboxes leaves out.
    monkeypatch.setattr(MailcowClient, "delete_domain", refuses)
    assert stop().json()["detail"] == "acme.example still has mailboxes. Delete them first, then stop its mail."
    assert asyncio.run(_mail_rows("acme.example"))


def test_stopped_mail_leaves_other_domains_alone(client, mailcow, cloudflare):  # noqa: F811
    people = seed_people(client)
    for name in ("acme.example", "shop.acme.example"):
        mailcow.add_domain(name)
        asyncio.run(_give("acme", mail=name))
    mailcow.add_mailbox("eve@shop.acme.example")
    assert client.delete(f"{URL}/acme.example", headers=people.owner).status_code == 200
    assert set(mailcow.domains) == {"shop.acme.example"} and set(mailcow.mailboxes) == {"eve@shop.acme.example"}


def test_platform_team_needs_nothing(client, mailcow, cloudflare):  # noqa: F811
    people = seed_people(client)

    async def platform_scope() -> None:
        async with session_scope() as session:
            team = await session.get(Tenant, await team_id("acme"))
            team.is_platform_scope = True

    asyncio.run(platform_scope())
    assert client.post(URL, headers=people.owner, json={"domain": "anything.example"}).status_code == 200
