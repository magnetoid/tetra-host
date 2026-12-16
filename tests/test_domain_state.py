"""The true state of an own address: proven, leading here, with a certificate, and reachable."""

import asyncio

import pytest

from app.config import get_settings
from app.models import Domain
from app.models.domain import DOMAIN_PENDING, DOMAIN_VERIFIED
from app.modules.domains.dns_lookup import DnsSilent, look_up
from app.modules.domains.service import DomainsService
from app.modules.domains.state import Server, state_of
from app.services.http import ProviderAPIError

TARGET = "edge.example"
HOST = "www.acme.example"
WORKS = Server(
    routing=True, addresses=frozenset({HOST, "acme.example"}), apps=frozenset({"blog"})
)


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "apps_base_domain", "apps.example")
    monkeypatch.setattr(settings, "cloudflare_saas_zone_id", "zone-1")
    monkeypatch.setattr(settings, "cloudflare_saas_cname_target", TARGET)


class FakeCloudflare:
    def __init__(self, ssl: str = "active", status: str = "active", fails: bool = False) -> None:
        self.answer = {"id": "ch-1", "status": status, "ssl": {"status": ssl}}
        self.fails = fails
        self.created: list[str] = []

    def is_configured(self) -> bool:
        return True

    async def get_custom_hostname(self, zone_id, hostname_id):
        if self.fails:
            raise ProviderAPIError(service="Cloudflare", message="down", status_code=502)
        return self.answer

    async def create_custom_hostname(self, zone_id, hostname):
        if self.fails:
            raise ProviderAPIError(service="Cloudflare", message="down", status_code=502)
        self.created.append(hostname)
        return {"id": "ch-2"}


def dns(**answers: list[str]):
    """``dns(**{"A www.acme.example": [...]})``. Everything else doesn't exist."""

    async def resolve(kind: str, name: str) -> list[str]:
        return answers.get(f"{kind} {name}", [])

    return resolve


LEADS_HERE = {f"A {HOST}": [TARGET + ".", "192.0.2.7"]}


def domain(hostname: str = HOST, status: str = DOMAIN_VERIFIED, cf: str = "ch-1") -> Domain:
    return Domain(
        tenant_id="t", project="blog", hostname=hostname, status=status, token="tok", cf_hostname_id=cf
    )


def see(row=None, *, resolver=None, cf=None, edge=WORKS):
    return asyncio.run(
        state_of(
            row or domain(), resolver=resolver or dns(**LEADS_HERE), cf=cf or FakeCloudflare(), edge=edge
        )
    )


def test_live_needs_everything():
    seen = see()
    assert (seen.state, seen.points_here, seen.certificate, seen.reason) == ("live", True, "active", "")


def test_waiting_until_it_is_proven():
    seen = see(domain(status=DOMAIN_PENDING, cf=""))
    assert (seen.state, seen.points_here, seen.certificate) == ("waiting", True, "waiting")
    assert seen.reason == "Add the TXT record that proves this address is yours, then check again."


@pytest.mark.parametrize(
    ("change", "points", "certificate", "reason"),
    [
        ({"resolver": dns()}, False, "active",
         "This address doesn't lead here yet. Add the CNAME record, then check again."),
        ({"resolver": dns(**{f"A {HOST}": ["198.51.100.1"], f"A {TARGET}": ["192.0.2.7"]})}, False, "active",
         "This address doesn't lead here yet. Add the CNAME record, then check again."),
        ({"cf": FakeCloudflare(ssl="pending_validation")}, True, "waiting",
         "The certificate is being made. This can take a few minutes."),
        ({"cf": FakeCloudflare(fails=True)}, True, "unknown",
         "Cloudflare doesn't answer, so nobody knows whether the certificate is ready."),
        ({"row": domain(cf="")}, True, "waiting",
         "The certificate couldn't be requested. Check again to retry."),
        ({"edge": Server(False, WORKS.addresses, WORKS.apps)}, True, "active",
         "Visitors can't reach apps on this server right now."),
        ({"edge": Server(None, None, None)}, True, "active",
         "The server doesn't answer, so nobody knows whether visitors get through."),
        ({"edge": Server(True, frozenset(), frozenset({"blog"}))}, True, "active",
         "The address isn't connected to the app yet. Check again to retry."),
        ({"edge": Server(True, frozenset(), frozenset())}, True, "active",
         "Deploy the app once more."),
    ],
)
def test_connecting_says_what_is_missing(change, points, certificate, reason):
    seen = see(**change)
    assert (seen.state, seen.points_here, seen.certificate, seen.reason) == (
        "connecting", points, certificate, reason,
    )


def test_without_cloudflare_certificates_are_not_handled_here(monkeypatch):
    monkeypatch.setattr(get_settings(), "cloudflare_saas_zone_id", "")
    seen = see(domain(cf=""))
    assert (seen.state, seen.certificate) == ("live", "none")


def test_top_level_domain_matches_by_ip():
    """example.com can't have a CNAME, so many providers answer with the addresses behind it."""
    resolver = dns(**{"A acme.example": ["192.0.2.7"], f"A {TARGET}": ["192.0.2.8", "192.0.2.7"]})
    assert see(domain("acme.example"), resolver=resolver).state == "live"
    only_v6 = dns(**{"AAAA acme.example": ["2001:DB8::7"], f"AAAA {TARGET}": ["2001:db8::7"]})
    assert see(domain("acme.example"), resolver=only_v6).state == "live"


@pytest.mark.parametrize(("status", "points"), [("active", True), ("pending", None)])
def test_behind_another_cloudflare_account_only_cloudflare_can_tell(status, points):
    """Its own proxy hides the CNAME. Cloudflare confirms a hostname once it leads here."""
    resolver = dns(**{f"A {HOST}": ["104.16.1.1"], f"A {TARGET}": ["104.18.2.2"]})
    assert see(resolver=resolver, cf=FakeCloudflare(status=status)).points_here is points


def test_cloudflare_that_hangs_gives_unknown(monkeypatch):
    class Slow(FakeCloudflare):
        async def get_custom_hostname(self, zone_id, hostname_id):
            await asyncio.sleep(30)

    monkeypatch.setattr("app.modules.domains.state._PATIENCE", 0.05)
    assert see(cf=Slow()).certificate == "unknown"


def test_lookup_that_hangs_gives_none():
    async def silent(kind, name):
        raise DnsSilent

    seen = see(resolver=silent)
    assert (seen.state, seen.points_here) == ("connecting", None)
    assert seen.reason == "DNS doesn't answer, so nobody knows where this address leads."


def test_look_up_gives_up_after_a_while(monkeypatch, tmp_path):
    slow = tmp_path / "dig"
    slow.write_text("#!/bin/sh\nexec sleep 30\n")
    slow.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    monkeypatch.setattr("app.modules.domains.dns_lookup._PATIENCE", 0.2)
    with pytest.raises(DnsSilent):
        asyncio.run(look_up("A", HOST))


@pytest.mark.parametrize(
    ("script", "answer"),
    [
        ("printf '%s\\n' 'edge.example.' '192.0.2.7'", ["edge.example.", "192.0.2.7"]),
        ("printf '%s\\n' '\"token\"'", ["token"]),
        ("exit 0", []),
        ("echo ';; communications error'; exit 9", None),
    ],
)
def test_look_up_reads_dig(monkeypatch, tmp_path, script, answer):
    fake = tmp_path / "dig"
    fake.write_text(f"#!/bin/sh\n{script}\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    if answer is None:
        with pytest.raises(DnsSilent):
            asyncio.run(look_up("TXT", HOST))
    else:
        assert asyncio.run(look_up("TXT", HOST)) == answer


def test_verify_again_retries_the_certificate(client, monkeypatch):
    from app.db import session_scope
    from tests.plugin_people import seed_people, team_id

    seed_people(client)
    cf = FakeCloudflare(fails=True)

    async def go() -> list[str]:
        team = await team_id("acme")
        async with session_scope() as session:
            row = domain(cf="")
            row.tenant_id = team
            session.add(row)
            await session.flush()
            service = DomainsService(cf_client=cf)
            found = []
            await service.verify_for_tenant(session, team, row.id)
            found.append(row.cf_hostname_id)
            cf.fails = False
            await service.verify_for_tenant(session, team, row.id)
            found.append(row.cf_hostname_id)
            await service.verify_for_tenant(session, team, row.id)
            return found

    assert asyncio.run(go()) == ["", "ch-2"]
    assert cf.created == [HOST]
